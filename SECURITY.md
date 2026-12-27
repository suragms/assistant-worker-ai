# Security Policy

## Supported Versions

| Version | Supported          |
| ------- | ------------------ |
| 1.1.x   | :white_check_mark: |
| 1.0.x   | no: upgrade        |

## Reporting a Vulnerability

If you discover a security vulnerability within Assistant Worker, please report it responsibly:

1. **Do NOT open a public GitHub issue** for sensitive security matters.
2. Email the maintainer directly at the contact address listed on the GitHub profile ([@suragms](https://github.com/suragms)).
3. Include detailed steps to reproduce the issue, along with relevant logs or environment details.

## Tool Approval and History
Every tool the AI can call passes one gate that asks on screen before a change. Each run is recorded on
this PC with its name, outcome and time, never its arguments or results. There is no operating-system
sandbox: code you allow to run has your own rights.

## Credential Handling

- API keys are stored in `%LOCALAPPDATA%\AssistantWorker\config\api_keys.json`, encrypted for your
  Windows account. That protects them from other accounts and from a copied disk, not from a program
  that runs as you. A version from before this change cannot read them and will ask for the key again.
- Each key is sent only to the service it belongs to: Google, OpenAI or Anthropic.
- Keys and passwords are taken out of log lines. Passwords, keys, PINs and card numbers are not
  added to memory.
- Remote control and phone pairing use local network encryption with one-time tokens and device verification.
