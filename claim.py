"""Retry Oracle Always Free A1 launch. Loops internally until LOOP_MINUTES elapses,
writes result.txt on success."""
import os
import sys
import time
import random
import oci

E = os.environ
config = {
    "user": E["OCI_USER"],
    "fingerprint": E["OCI_FINGERPRINT"],
    "tenancy": E["OCI_TENANCY"],
    "region": E["OCI_REGION"],
    "key_content": E["OCI_KEY"],
}
oci.config.validate_config(config)
compute = oci.core.ComputeClient(config, retry_strategy=oci.retry.NoneRetryStrategy(), timeout=(30, 120))
network = oci.core.VirtualNetworkClient(config, retry_strategy=oci.retry.NoneRetryStrategy(), timeout=(30, 120))

NAME = "kingscloud-01"
TRY_CONFIGS = [(2, 12), (1, 6)]
LOOP_MINUTES = int(E.get("LOOP_MINUTES", "0"))
DEADLINE = time.time() + LOOP_MINUTES * 60
RETRYABLE = ("out of host capacity", "toomanyrequests", "too many requests", "internalerror")


def existing_a1():
    try:
        insts = oci.pagination.list_call_get_all_results(compute.list_instances, E["OCI_TENANCY"]).data
    except Exception as e:
        print(f"instance check failed ({type(e).__name__}) - treating as none", flush=True)
        return []
    return [i for i in insts if i.shape == "VM.Standard.A1.Flex" and i.lifecycle_state not in ("TERMINATED", "TERMINATING")]


def public_ip(instance_id):
    for att in compute.list_vnic_attachments(E["OCI_TENANCY"], instance_id=instance_id).data:
        ip = network.get_vnic(att.vnic_id).data.public_ip
        if ip:
            return ip
    return None


def try_once(attempt):
    """Returns 'success', 'exists', 'retry', or 'fatal'."""
    if existing_a1():
        print("An A1 instance already exists - nothing to do.", flush=True)
        return "exists"

    for n, (ocpus, mem) in enumerate(TRY_CONFIGS):
        if n:
            time.sleep(30)
        details = oci.core.models.LaunchInstanceDetails(
            compartment_id=E["OCI_TENANCY"],
            availability_domain=E["OCI_AD"],
            display_name=NAME,
            shape="VM.Standard.A1.Flex",
            shape_config=oci.core.models.LaunchInstanceShapeConfigDetails(ocpus=ocpus, memory_in_gbs=mem),
            source_details=oci.core.models.InstanceSourceViaImageDetails(
                image_id=E["OCI_IMAGE_ID"], boot_volume_size_in_gbs=150
            ),
            create_vnic_details=oci.core.models.CreateVnicDetails(subnet_id=E["OCI_SUBNET_ID"], assign_public_ip=True),
            metadata={"ssh_authorized_keys": E["SSH_PUBLIC_KEY"]},
        )
        try:
            inst = compute.launch_instance(details).data
        except oci.exceptions.ServiceError as e:
            msg = f"{e.code} {e.message}".lower()
            if e.status == 429 or e.status >= 500 or any(r in msg for r in RETRYABLE):
                print(f"attempt {attempt} - {ocpus} OCPU / {mem} GB: {e.status} {e.message}", flush=True)
                continue
            print(f"Non-retryable error: {e.status} {e.code} {e.message}", flush=True)
            return "fatal"
        except (oci.exceptions.RequestException, oci.exceptions.ConnectTimeout) as e:
            print(f"attempt {attempt} - network problem: {type(e).__name__}", flush=True)
            return "retry"

        print(f"SUCCESS: launched {ocpus} OCPU / {mem} GB, waiting for RUNNING...", flush=True)
        oci.wait_until(compute, compute.get_instance(inst.id), "lifecycle_state", "RUNNING", max_wait_seconds=900)
        ip = public_ip(inst.id) or "unknown"
        with open("result.txt", "w") as f:
            f.write(f"Instance {NAME} is RUNNING\nShape: {ocpus} OCPU / {mem} GB\nPublic IP: {ip}\n")
        print("Instance is RUNNING.", flush=True)
        return "success"

    return "retry"


attempt = 0
while True:
    attempt += 1
    status = try_once(attempt)
    if status == "fatal":
        sys.exit(1)
    if status in ("success", "exists"):
        sys.exit(0)
    if time.time() >= DEADLINE:
        print("Run time budget reached - next scheduled run continues.", flush=True)
        sys.exit(0)
    wait = 300 + random.randint(0, 120)
    print(f"attempt {attempt}: no capacity - next try in {wait}s", flush=True)
    time.sleep(wait)
