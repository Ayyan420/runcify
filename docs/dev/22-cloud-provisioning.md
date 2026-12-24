# Cloud server provisioning (Linode, Hetzner Cloud, AWS EC2 and Contabo) and snapshots

Add capacity from the admin instead of by hand. Not tested against a live Linode account yet,
only with mocks, so try it first with the smallest machine type. Both providers work the same way; pick the provider on the Cloud provider account.

## Turn it on

```
ALLOW_CLOUD_PROVISIONING=True
```

The SSH key for new servers is made by itself the first time and kept in the `runcify_server_keys` volume. **Back that volume up**: without the key
the platform cannot reach the servers it made. To use your own key, set `PROVISION_SSH_KEY_PATH` (its `.pub` file must sit next to it).

Give the account a token: set a Cloud provider account's `credential_secret_ref` to `env:LINODE_API_TOKEN` or `env:HCLOUD_TOKEN`
(and export that variable for the worker), or add an Integration credential for the provider (Linode or Hetzner), key `token`.
For Hetzner create a read and write token in a Hetzner Cloud project.


## Use it

Admin, Server provision requests, Add: account, a name, the provider region (`eu-central`), and the machine
type (Linode `g6-standard-2`, Hetzner `cx22`). Hetzner regions are `fsn1`, `nbg1`, `hel1`, `ash`, `hil` and `sin`. Saving starts a worker task that:

1. creates the machine with cloud-init that installs Docker, makes an unprivileged `runcify` user
   with your public key, and opens only SSH, 80 and 443;
2. waits for it to boot and for Docker to answer over SSH;
3. starts the web proxy (Traefik) there, which receives the visitors and gets the HTTPS certificates;
4. registers a Server (CPU, RAM and disk read from Linode; command runner "SSH + Docker CLI") that new
   projects can be placed on.

Each step shows in the request's status. If anything fails after the machine exists, it is deleted again
so it does not keep billing, and the reason is stored on the request. If even that deletion fails the
message says so, and you must delete the machine at the provider yourself.

A server you add by hand over SSH needs the web proxy too: Admin, Servers, "Install or repair the web proxy". Without it nobody can open an app there.

## Servers that are bought automatically

For plans with **Requires dedicated server**. When a customer pays, a server is ordered at your cloud provider, the project is deployed on it, and when
the project is deleted the server is deleted as well. It spends your money, so it is off until you switch it on:

1. `ALLOW_CLOUD_PROVISIONING=True` in `backend/.env`, and a Cloud provider account with its token (above).
2. Admin, Deployment regions: give each region its cloud account and the provider's region id.
3. Admin, Plans: tick "Requires dedicated server" and add a **server size** for each cloud. It needs the memory of production and all included stagings, plus about 1 GB. A size that is too small is refused before anything is bought (not at Contabo, which does not tell the size first).
4. Admin, DNS settings: so the address of a project on its own server points there by itself.
5. Admin, Platform configuration, Dedicated servers: set the most servers allowed, tick the switch, save. "Is it ready?" lists what is still missing.

What protects you:

- Nothing is bought for a trial or a free plan, only for a paid subscription. These plans have no free trial while the switch is on. Changing to one charges the difference first; a refused card buys nothing.
- One project gets one server, also when a payment message arrives twice.
- At the limit the plan cannot be ordered any more, so nobody pays for a server you do not want to buy.
- You get an e-mail for every order, failure and removal (to the support address in Branding). A failed order is tried again every hour, three times in all, and the machine is deleted.
- When a project is no longer paid, its apps stop and its server stays, because the data is on it. You get an e-mail: delete the project to stop paying for the server.

Staging that sleeps on another server than the main one is not started by a visit. Set **Staging sleep hours** to 0 on these plans.

Tested with a stand-in for the cloud, not with a real account. Buy the smallest size once yourself before you offer it to customers.

## Remove one

Select the request and use "Destroy the cloud server". It is refused while any customer environment
that is not stopped still runs on it, so move or delete those first.

## Notes

- The private key never leaves the worker. Only the public key goes into cloud-init.
- A machine's root password is random, never stored, and not needed (SSH key only).
- Linode, Hetzner and AWS EC2 are built; another provider needs a client with the same shape as `LinodeClient`.


## AWS EC2

Create an IAM user that may run, describe, terminate and image instances, import key pairs, and create one security group
(`ec2:RunInstances`, `DescribeInstances`, `TerminateInstances`, `DescribeInstanceTypes`, `ImportKeyPair`, `DescribeKeyPairs`,
`CreateSecurityGroup`, `DescribeSecurityGroups`, `AuthorizeSecurityGroupIngress`, `CreateImage`, `DescribeImages`,
`DeregisterImage`, `DeleteSnapshot`, `CreateTags`, plus `ssm:GetParameter` for the Ubuntu image id). The credential is
`ACCESS_KEY_ID:SECRET_ACCESS_KEY` in the env variable named by `credential_secret_ref` (`env:YOUR_VAR`). Add a Cloud provider
account with provider "AWS EC2", then a provision request with the AWS region (`eu-central-1`) and an instance type
(`t3.medium`, or Arm `t4g.medium`). The machine gets a 40 GB gp3 disk, Ubuntu 24.04, IMDSv2 only, and the group `runcify-servers`
(ports 22, 80, 443 open). AWS has no simple price call, so the new Server's monthly cost is 0: fill it in on the Server.

## Contabo

The credential is `CLIENT_ID:CLIENT_SECRET:API_USER:API_PASSWORD` from Contabo's control panel, API. A machine type is a product id such as `V45`; a region is `EU`, `US-central`, `SIN` and so on. Contabo bills by the month: removing a server cancels it at the end of the month you paid. Its API does not tell a price, so fill in the monthly cost yourself. Tested with stand-ins only.

## Whole-server snapshots

Admin, Servers: select a cloud-provisioned server and run "Take a whole-server snapshot". It appears under Server snapshots as
Creating, and a task checks the provider every 15 minutes until it is Ready. "Delete at the provider" removes it and stops
its storage cost. Providers: a Linode image from the main disk, a Hetzner snapshot, an AWS AMI (no reboot, crash-consistent).
Set `AUTO_SERVER_SNAPSHOTS=True` to take one every Sunday night and keep the newest `AUTO_SNAPSHOT_KEEP` (default 3) per server.

Restoring is done at the provider (create a server from the image, then add it as a Server). It is not automatic on purpose:
an automatic cross-region failover that guesses wrongly can run two copies of a database at once. Daily backups of the
databases are still the recovery path for customer data; snapshots are for losing the whole machine.
