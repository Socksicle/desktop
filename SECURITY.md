# Security Policy

## Supported versions

The project does not publish a formal support window for release versions. Please report issues against the latest published Socksicle release when possible; older releases and development builds may not receive fixes.

## Reporting a vulnerability

Please do not disclose suspected vulnerabilities in a public issue, discussion, or pull request.

1. If GitHub's **Report a vulnerability** option is available for this repository, use it to submit a private report: [Report a vulnerability](https://github.com/Socksicle/desktop/security/advisories/new).
2. If private reporting is unavailable, open a [new issue](https://github.com/Socksicle/desktop/issues/new) containing only a request for a private reporting channel. Do not include exploit details or sensitive data in that public issue.

Include the affected Socksicle version and platform, the impact, steps to reproduce, and a minimal proof of concept where safe. Redact credentials, subscription URLs or tokens, IP addresses, and other personal data. Do not test against systems or accounts you do not own or have explicit permission to assess.

The maintainers will review reports and coordinate a fix and disclosure where feasible. This project does not currently publish a response-time or remediation-time guarantee. Please allow maintainers a reasonable opportunity to investigate before sharing details publicly.

## Local data considerations

Socksicle stores configuration and subscription data on the local machine. Some credential fields are encrypted using AES-GCM, but the key is bundled with the application, so this is not protection against a person who can access the application files or the same user account. Profile exports may contain credentials in plaintext. Treat config files, exports, logs, and subscription URLs as sensitive, and redact them before sharing diagnostic information.
