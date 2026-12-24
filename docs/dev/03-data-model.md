# Data model

```
User ── owns ── Workspace ──< Project ─┬── Subscription ── Plan
  │                                    ├── GitHubInstallation, ProjectRuntimeConfig
  │                                    ├──< ProjectMember, ProjectInvitation, StagingAccess
  │                                    ├──< Notification, NotificationWebhook
  │                                    └──< Environment ─┬──< Deployment
  │                                                      ├──< Domain, Secret, AlertRule
  │                                                      ├──< BackupRecord ──< BackupCopy
  │                                                      └── Server ── DeploymentRegion
  └──< AuditEvent, Ticket, KnownDevice
```

## Rules

- **Tenant rule.** Every query for something of a customer goes through `for_user(request.user)` (the project's workspace, or a membership). Someone else's object is a 404. Add a test for it with every new address.
- Business tables use UUID keys. Projects and subscriptions are soft-deleted: `deleted_at` is set, and normal queries leave them out.
- A deployment is history. Trying again makes a new row.
- Secrets, tokens and webhook addresses are encrypted in the database with `FIELD_ENCRYPTION_KEY` and never returned by the API.
- Settings an operator may want to change are rows (branding, PlatformConfig, EmailConfig), not code.
- Prices are whole cents. `billing/pricing.py` is the only place that adds them up.

## Tables

Written from the code with `python manage.py write_reference`. `id` and the created/updated times are left out. An arrow points at the table a field refers to.

<!-- generated: python manage.py write_reference -->

### accounts

| Table | What it holds | Fields |
|---|---|---|
| KnownDevice | A browser this person has signed in with before | user → User, fingerprint, label, first_seen, last_seen |
| SSHPublicKey | A key for the SSH terminal | user → User, label, public_key, fingerprint, last_used_at |
| TwoFactor | The authenticator app of an account, with recovery codes | user → User, secret, recovery_hashes, enabled_at |
| User | A person who can sign in | password, last_login, is_superuser, email, email_verified_at, first_name, last_name, avatar, is_active, is_staff |

### workspaces

| Table | What it holds | Fields |
|---|---|---|
| Workspace | The home of a customer's projects. Each account owns one | name, owner → User |

### projects

| Table | What it holds | Fields |
|---|---|---|
| CustomRole | A named role a workspace owner builds on one of the built-in roles ("Contractor" = developer without production, "Accountant" = billing viewer) | workspace → Workspace, name, base_role, production_access, description |
| DeletedProject | Projects that were deleted (a view for staff, no table of its own) | workspace → Workspace, name, stack, stack_version, backups_open, staging_prefix, restrict_staging, pin_base_image, edition, enterprise_repo, enterprise_branch, region_code, source_stack → SourceStack, enterprise_token, database, deployment_project_ref |
| GitHubInstallation | The repository of a project, and the GitHub App installation that gives access to it | project → Project, installation_id, repo_full_name, default_branch, repo_source, webhook_secret, last_webhook_at |
| Project | An app with its stack, version, database and region | workspace → Workspace, name, stack, stack_version, backups_open, staging_prefix, restrict_staging, pin_base_image, edition, enterprise_repo, enterprise_branch, region_code, source_stack → SourceStack, enterprise_token, database, deployment_project_ref |
| ProjectInvitation | An invitation by e-mail that is not accepted yet | project → Project, email, role, invited_by → User, token, github_username, expires_at, accepted_at |
| ProjectMember | A person in a project, with a role | project → Project, user → User, role, custom_role → CustomRole, github_username, github_state |
| ProjectRuntimeConfig | Per-project deployment settings | project → Project, root_directory, install_command, build_command, start_command, output_directory, app_port, health_check_path, migration_command, worker_command, scheduler_command, dockerfile_path, build_context, odoo_addons_paths, odoo_filestore_path, odoo_update_policy, odoo_modules, staging_scrub_sql |
| StagingAccess | A person the Owner allowed to change staging and development environments, when the project limits it (Project.restrict_staging) | project → Project, user → User |

### github_integration

| Table | What it holds | Fields |
|---|---|---|
| GitHubInstallationLink | What one person may use of one installation of the GitHub App | user → User, installation_id, account, all_repos, repos, verified_at |

### environments

| Table | What it holds | Fields |
|---|---|---|
| AlertRule | A limit a customer set, for example CPU above 90% for 10 minutes | environment → Environment, metric, threshold, enabled, firing, last_fired_at |
| BackupAccessRequest | A customer asking to see the backups of a project whose backups are hidden | project → Project, requested_by → User, message, status, reply, handled_by → User, handled_at |
| BackupCopy | One more copy of a backup, in one of the extra storages (infrastructure.BackupStorage) | backup → BackupRecord, storage → BackupStorage, storage_key, copied_at, verified_at, error |
| BackupGrant | Access to a project's backups for one person while the project's backups are hidden | project → Project, user → User, backup → BackupRecord, granted_by → User, note, expires_at, revoked |
| BackupRecord | One backup: where it is, its size and checksum, and when it was last read back | environment → Environment, kind, storage_key, size_bytes, checksum, is_weekly_marker, copy_storage_key, copy_target, copied_at, copy_verified_at, copy_error, verified_restored_at |
| Deployment | One build and start of a commit. Never changed afterwards | environment → Environment, git_commit_sha, image_ref, status, triggered_by, odoo_modules, github_delivery_id, started_at, finished_at, reuse_image, log_ref, commit_message, commit_author, commit_url |
| Domain | An address of an environment: the free one, or the customer's own | environment → Environment, hostname, kind, dns_ok, dns_checked_at, dns_message, ssl_status, ssl_source, custom_certificate_pem, custom_private_key_pem, custom_ssl_uploaded_at, ssl_expires_at, ssl_warned_days |
| Environment | A running copy of a project: production, staging or development, with its branch and server | project → Project, kind, branch, status, container_ref, keep_awake, last_active_at, last_net_bytes, db_ref, db_url, server → Server, ram_mb_override, cpu_override, allow_outgoing_mail, deploy_lock_acquired_at, maintenance_mode |
| LogCursor | Where the access-log reader stopped, so each run only reads new lines | path, inode, offset |
| MetricSample | One CPU/memory reading of a running environment, taken every minute (environments/monitoring.py) | environment → Environment, cpu_percent, ram_used_mb |
| RequestStat | One minute of traffic for an environment, summed from the proxy access log (environments/accesslog.py) | environment → Environment, minute, requests, errors, total_ms |
| RouteStat | One hour of one URL path (ids folded to :id) for an environment: powers the slow-routes list | environment → Environment, hour, path, requests, total_ms |
| Secret | An encrypted environment variable | environment → Environment, key, value |
| UptimeCheck | One HTTP probe of an environment's public address (environments/monitoring.py) | environment → Environment, ok, status_code, response_ms, error |

### billing

| Table | What it holds | Fields |
|---|---|---|
| CustomInvoice | An invoice written by staff: any lines and amounts, for one customer workspace (optionally about one project) | workspace → Workspace, project → Project, number, title, note, currency, amount_cents, status, due_date, send_to_customer, sent_at, paid_at, reminders_sent, issued_by → User |
| CustomInvoiceLine | Custom invoice line | invoice → CustomInvoice, description, quantity, unit_price |
| Invoice | A card or bank payment of a subscription, as the customer sees it | subscription → Subscription, amount_cents, status, provider_invoice_id |
| ManualPayment | A customer's claim that they paid by transfer; staff approve or reject it after checking the receipt | subscription → Subscription, method → ManualPaymentMethod, submitted_by → User, months, amount_cents, reference, receipt, status, reviewer_note, reviewed_by → User, reviewed_at |
| ManualPaymentMethod | Bank details a customer pays into | title, instructions, is_active |
| Plan | What customers buy: sizes, limits, backups and price | name, stack, production_cpu, production_ram_mb, production_workers, staging_cpu, staging_ram_mb, storage_gb, included_staging_count, backup_retention_daily, backup_retention_weekly, scheduled_backups_per_day, requires_dedicated_server, staging_ram_percent, staging_cpu_percent, staging_sleep_hours, allow_trial, staff_only, dev_instances_allowed, is_featured, features_text, max_extra_ram_gb, max_extra_storage_gb, max_extra_staging_count, price_monthly_cents, price_annual_cents, stripe_price_monthly_id, stripe_price_annual_id, is_active |
| PlanRegionPrice | The whole price of a plan in one region | plan → Plan, region → DeploymentRegion, price_monthly_cents, price_annual_cents |
| PlanServerSize | The machine a plan with its own server gets, one row per cloud provider | plan → Plan, provider, size |
| PricingRule | The source of truth for what each unit of resource costs | resource_type, stack, unit_price_monthly_cents, unit_price_annual_cents, is_active |
| ProcessedWebhookEvent | Payment messages that were handled, so that one that arrives twice does nothing | event_key, processed_at |
| Subscription | The plan of a project, its state and its add-ons | project → Project, plan → Plan, status, billing_period, trial_ends_at, current_period_end, past_due_at, payment_provider, provider_customer_id, provider_subscription_id, pending_plan → Plan, pending_billing_period, extra_staging_count, extra_storage_gb, extra_ram_gb, extra_usage_billed_through |

### infrastructure

| Table | What it holds | Fields |
|---|---|---|
| BackupStorage | A place that keeps an extra copy of every backup | name, kind, is_active, directory, host, port, username, password, private_key, host_key, bucket, region, endpoint_url, access_key_id, secret_access_key, refresh_token, folder_id, last_ok_at, last_error |
| CloudProviderAccount | An account at Linode, Hetzner, AWS or Contabo | name, provider, credential_secret_ref, is_active |
| DeploymentRegion | Customer-selectable deployment region | provider_account → CloudProviderAccount, code, label, provider_region, monthly_adjustment_cents, is_active, sort_order |
| DnsProvider | Where your platform domain's DNS lives, so the platform can point a project's address at the right server by itself | provider, zone, api_token, enabled, last_ok_at, last_error |
| EnterpriseSource | Where the Odoo Enterprise addons come from | mode, repo, branch_pattern, token, last_test_at, last_test_result |
| IntegrationCredential | An encrypted key for an outside service | service, name, key, value, is_active, notes |
| ManagedDnsRecord | An address record this platform created | fqdn, content, environment_id |
| Server | A machine that runs customers' apps | name, provider, region, hostname_or_ip, total_cpu, total_ram_mb, total_disk_gb, is_dedicated, dedicated_to_workspace → Workspace, tags, monthly_cost_cents, status, is_draining, deployment_engine_ref, command_runner, ssh_user, ssh_port, ssh_key_path, last_capacity_alert_at, last_load_alert_at |
| ServerProvisionRequest | The order of a cloud server and how far it is | account → CloudProviderAccount, name, region, region_code, plan_type, status, detail, instance_id, server → Server, project → Project |
| ServerSample | How busy a whole server is (not only customer apps), read every five minutes by infrastructure/tasks.py | server → Server, cpu_percent, ram_percent, disk_percent |
| ServerSnapshot | A whole-server image taken at the cloud provider (disk and everything on it) | server → Server, label, provider_ref, status, detail |

### branding

| Table | What it holds | Fields |
|---|---|---|
| BrandConfig | Name, logo, colours and texts of your brand (one row) | product_name, hero_title, hero_subtitle, comparison_names, logo, logo_url, favicon, favicon_url, primary_color, support_email, default_environment_domain, google_oauth_enabled, google_oauth_client_id, seo_title, seo_description, seo_keywords, seo_og_image, team_kicker, team_title, team_intro, contact_kicker, contact_title, contact_intro, contact_response_text, contact_enterprise_title, contact_enterprise_text, seo_twitter_handle, google_analytics_id, google_tag_manager_id, meta_pixel_id, google_site_verification, bing_site_verification, footer_tagline, copyright_name, terms_of_service, privacy_policy |
| ComparisonRow | A row of the home page comparison table | feature, detail, ours, other_1, other_2, other_3, sort_order, is_active |
| ContactMessage | Every public-website contact-form submission, persisted regardless of whether the notification email succeeds | name, email, message, handled_at, notified |
| DatabaseOption | Operator-controlled free/open-source database catalog for project creation | key, label, description, supported_stacks, is_active, sort_order |
| EmailConfig | How the platform sends e-mail (one row) | provider, enabled, from_name, from_email, reply_to_email, host, port, security, username, password, timeout_seconds, oauth_client_id, oauth_client_secret, oauth_refresh_token, oauth_tenant_id |
| FaqItem | A question on the home page | question, answer, sort_order, is_active |
| FeatureCard | A feature card in the home page grid | title, text, icon, tags, wide, sort_order, is_active |
| FooterLink | A link in the public page footer | group, label, url, new_tab, sort_order, is_active |
| HelpArticle | A page of your own under Help | title, slug, body, sort_order, is_active |
| PageSeo | Title and description of one public page, for search engines and shared links | path, title, description, hide_from_search |
| PlatformBackupRecord | A backup of the platform's own database | storage_key, size_bytes, checksum |
| PlatformConfig | The switches and limits of the platform (one row) | staging_sleep_hours, min_staging_ram_mb, min_staging_cpu, min_production_ram_mb, min_production_cpu, deployment_mode, payment_provider, payment_public_label, currency_code, trial_days, max_trial_projects, require_verified_email, trial_grace_days, suspend_after_days, reminder_days, auto_buy_dedicated_servers, max_auto_servers, unpaid_start_days, max_import_gb, server_alert_percent, ticket_autoclose_days, deleted_backup_days, backups_enabled, main_backup_storage → BackupStorage, backup_target, backup_local_directory, backup_copy_target, backup_copy_local_directory, backup_times_utc, customer_downloads_enabled, staging_restore_enabled, development_database_mode, self_backup_enabled, self_backup_retention_count, manual_backup_retention_days, safety_backup_retention_days, delete_expired_backups, min_free_disk_percent |
| SocialLink | Footer social/profile links | platform, label, url, is_active, sort_order |
| SourceStack | A stack made from the operator's own source code: your product, which customers extend with their repository | key, label, subtitle, logo, repo_full_name, token, versions, dockerfile_path, addons_path, app_port, health_check_path, database, staff_only, is_active, sort_order |
| StackConfig | The stacks and versions customers can pick | stack, label, subtitle, versions, allowed_database_keys, default_database_key, is_active, sort_order, logo, staff_only, template_repo |
| TeamMember | A person on the public team section | name, role_title, photo, bio, linkedin_url, github_url, portfolio_url, is_active, sort_order |

### notifications

| Table | What it holds | Fields |
|---|---|---|
| Broadcast | A message staff sent to many people at once: kept as a log of what was sent, to whom, and by whom | title, body, level, link, audience, send_email, people, bells, emailed, email_failed, created_by → User |
| EmailLog | One row per e-mail the platform tried to send, so support can answer "did my e-mail go out?". Bodies are never stored | to_email, subject, outcome, error, attachments |
| Notification | A message about a project, shown in the console and optionally e-mailed | project → Project, kind, severity, title, message, read_at |
| NotificationPreference | One person's choice to get, or not get, an email for a kind of notification | user → User, kind, email |
| NotificationWebhook | A chat or HTTP address a project's notifications are also sent to (Slack, Discord or a plain JSON webhook) | project → Project, kind, label, url, enabled, last_status, last_sent_at |

### support

| Table | What it holds | Fields |
|---|---|---|
| Ticket | A customer's request for help | user → User, project → Project, subject, status, category, priority, rating, rating_comment, assigned_to → User |
| TicketAttachment | A file on a ticket message (screenshot, log) | message → TicketMessage, file, name, size, content_type |
| TicketMessage | Ticket message | ticket → Ticket, author → User, is_staff_reply, is_internal, body |

### audit

| Table | What it holds | Fields |
|---|---|---|
| AuditEvent | Who did what, and when | actor_user → User, action, target_type, target_id, metadata |

### core

| Table | What it holds | Fields |
|---|---|---|
| JobHeartbeat | When each background job last ran | name, last_run, ok, detail |

<!-- /generated -->
