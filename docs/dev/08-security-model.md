# Security model

Customers run their own code on shared servers. The platform has to make sure that this code cannot read another customer's data, reach the platform, or take over the server.

## Between customers

- Each environment has a network of its own with its database. The app also joins the network of the proxy, so that visitors reach it. A rule in the app's own network space refuses every connection the app itself opens to that network, so it cannot reach another customer's app or the platform there. The app has no rights to remove the rule. A container that restarts by itself gets it back within five minutes.
- Each environment has its own database container with its own password.
- Containers run without new privileges, without raw network access, with limits for CPU, memory and processes, and as a user without rights. No customer container gets the Docker socket.
- Every query of the API starts from the signed-in person (`for_user`). Someone else's object is a 404. Tests cover it.

## Secrets

- Variables, tokens, certificates and backups are encrypted with `FIELD_ENCRYPTION_KEY`. The API never returns a secret.
- They reach a container as environment variables when it starts, never in an image. Build logs are cleaned of passwords, tokens and keys.

## Staff

- Staff sign in to the admin with a password and a code sent by e-mail.
- Signing in as a customer is recorded and limited: no paying, deleting, changing the account, downloading backups or replacing production data.
- What staff do with a customer's project is in the audit log.

## From outside

- Messages from GitHub and Stripe are accepted only with a valid signature, and applied once.
- Sign-in, codes, sign-up and the contact form have strict limits per address.
- The web process has no access to Docker. Only the workers and the terminal do.

## What is not covered

- **Containers share the kernel of their server.** This is not the wall between virtual machines. For customers you do not trust, or with strict demands, use a plan with its own server.
- **Builds run the customer's code** on the server where the app will run, with a time limit. Keep the platform and customers' apps on different servers when strangers can sign up.
- **Storage** is measured and warned about, not cut off at the exact gigabyte.
- Copies of production in staging hold real personal data.

## Before you let customers in

- [ ] Two test accounts cannot see each other's projects, logs or backups
- [ ] `python manage.py doctor` reports nothing
- [ ] `DEBUG=False`, and `FIELD_ENCRYPTION_KEY` is stored outside the server
- [ ] Staff accounts use their own address and a strong password
- [ ] The firewall allows only 80, 443 and SSH
- [ ] A backup was restored once

## GitHub access

The App's token can read every repository of an installation, whoever asks, and installation ids can be guessed. So `github_integration/access.py` asks GitHub, with the person's own sign-in, what they may open, and every use of an installation is checked against that answer: listing repositories, detecting a stack, creating a project. The sign-in carries a one-time `state` tied to the account that started it.

## Unconfirmed addresses

An account with an unconfirmed address cannot create projects (`accounts/emailverify.py`), so free trials cannot be collected with made-up addresses. The rule is off while the installation cannot send e-mail, and never applies to staff.

## Sessions

A new password ends every session made with the old one (`CHECK_REVOKE_TOKEN`). When a person proves an address for the first time (Google, GitHub, an e-mailed code or a reset link), a password and SSH keys that were set before that stop working, because whoever registered the address may have been someone else. Two-factor is never dropped that way.

Staff signed in as a customer cannot pay, delete, change the account, download backups or replace production data.
