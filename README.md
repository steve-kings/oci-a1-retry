# oci-a1-retry

GitHub Actions job that retries creating an Oracle Cloud Always Free `VM.Standard.A1.Flex` instance every 10 minutes until capacity is available, opens an issue when it succeeds, then disables itself.

All account values are stored as encrypted repository secrets; nothing sensitive is in this repo.
