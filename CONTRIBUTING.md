# Contributing

Bug reports, documentation corrections and focused pull requests are welcome. This is a Windows preview project; include the environment and the actual behavior you observed.

## Report a problem

Include the project version, Windows version, whether the failure occurs on the server or Agent PC, direct HTTPS versus bridge transport, steps to reproduce, expected behavior and a short relevant log excerpt. Use sample hostnames/IPs and remove tokens, authorization codes, credentials and private screenshots.

For desktop problems, say whether the selected Windows account is logged in and unlocked and whether RDP is connected. For startup problems, distinguish OS boot, user logon, process start and remote-use ON/OFF.

## Develop

Follow [build instructions](docs/build.md). Keep `uv.lock` pinned. A new dependency or version change should be intentional and explained in the pull request. For a behavior fix, include a test which demonstrates the affected behavior and run the relevant checks. Documentation-only changes can be checked for accurate commands and working links.

Keep changes focused. Preserve existing registrations and secrets during updates. Do not automatically replay a desktop action after a transport failure whose outcome is unknown.

## Share a change

Describe the problem, resulting behavior, validation and any Windows or deployment conditions you could not test. Keep screenshots and logs free of private data. Project contributions are provided under the repository's MIT license; third-party material must retain its required attribution and license.

For vulnerabilities, use [SECURITY.md](SECURITY.md).
