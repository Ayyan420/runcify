// Mirrors docs/dev/03-data-model.md and docs/dev/04-api-reference.md shapes.

export interface SocialLink {
  platform: "linkedin" | "github" | "facebook" | "x" | "instagram" | "youtube" | "other";
  label: string;
  url: string;
}

export interface TeamMember {
  name: string;
  role_title: string;
  bio: string;
  linkedin_url: string;
  github_url: string;
  portfolio_url: string;
  photo_url: string;
}

export interface Brand {
  product_name: string;
  logo_url: string;
  favicon_url: string;
  primary_color: string;
  support_email: string;
  default_environment_domain: string;
  google_oauth_enabled: boolean;
  google_oauth_client_id: string;
  currency_code: string;
  trial_days: number;
  seo_title: string;
  seo_description: string;
  seo_keywords: string;
  seo_og_image_url: string;
  social_links: SocialLink[];
  team_members: TeamMember[];
  terms_of_service: string;
  privacy_policy: string;
}

export interface StackConfig {
  stack: Stack;
  label: string;
  subtitle: string;
  versions: string[];
  allowed_database_keys: DatabaseOption["key"][];
  default_database_key: DatabaseOption["key"] | "";
  is_active: boolean;
}

export interface DatabaseOption {
  key: "none" | "postgres" | "mysql" | "mariadb" | "mongodb" | "valkey" | "minio" | "external";
  label: string;
  description: string;
  supported_stacks: Stack[];
  is_active: boolean;
}

export interface Plan {
  id: string;
  name: string;
  stack: "any" | Stack;
  production_cpu: string;
  production_ram_mb: number;
  production_workers: number;
  staging_cpu: string;
  staging_ram_mb: number;
  storage_gb: number;
  included_staging_count: number;
  backup_retention_daily: number;
  backup_retention_weekly: number;
  scheduled_backups_per_day: number;
  requires_dedicated_server: boolean;
  max_extra_ram_gb: number;
  max_extra_storage_gb: number;
  price_monthly_cents: number;
  price_annual_cents: number;
  currency_code: string;
  extra_staging_monthly_cents: number;
  extra_staging_annual_cents: number;
  extra_storage_gb_monthly_cents: number;
  extra_ram_gb_monthly_cents: number;
}

export type SubscriptionStatus =
  | "trialing"
  | "active"
  | "past_due"
  | "grace"
  | "suspended"
  | "expired"
  | "cancelled";

export interface Subscription {
  id: string;
  plan: Plan;
  status: SubscriptionStatus;
  billing_period: "monthly" | "annual";
  trial_ends_at: string | null;
  current_period_end: string | null;
  extra_staging_count: number;
  extra_storage_gb: number;
  extra_ram_gb: number;
}

export type Stack = "odoo" | "node" | "python_django" | "python_fastapi" | "python_flask" | "dockerfile";

export interface Project {
  id: string;
  name: string;
  stack: Stack;
  stack_version: string;
  database: DatabaseOption["key"];
  created_at: string;
  subscription: Subscription | null;
  runtime_config: ProjectRuntimeConfig | null;
  current_user_role: "owner" | "admin" | "developer" | "tester" | "billing_viewer" | null;
  github_repo_full_name: string;
  github_repo_url: string;
}

export interface ProjectRuntimeConfig {
  root_directory: string;
  install_command: string;
  build_command: string;
  start_command: string;
  output_directory: string;
  app_port: number;
  health_check_path: string;
  migration_command: string;
  worker_command: string;
  scheduler_command: string;
  dockerfile_path: string;
  build_context: string;
  odoo_addons_paths: string[];
  odoo_filestore_path: string;
  odoo_update_policy: "changed_modules" | "manual" | "none";
  odoo_modules: string[];
}

export interface Domain {
  id: string;
  hostname: string;
  kind: "default_subdomain" | "custom";
  ssl_status: "pending" | "active" | "error";
  ssl_source: "auto" | "custom";
  custom_ssl_uploaded_at: string | null;
  created_at: string;
}

export type EnvironmentStatus = "provisioning" | "running" | "stopped" | "failed" | "deleting";

export interface Environment {
  id: string;
  kind: "production" | "staging" | "development";
  branch: string;
  status: EnvironmentStatus;
  // docs/dev/15-custom-domains.md: index 0 is always the default
  // subdomain (created at project-creation time); any others are
  // customer-added custom domains.
  domains: Domain[];
  // Which region this environment is placed in -- see
  // docs/dev/13-infrastructure-and-placement.md. Never the specific
  // server (name/provider/cost are operator-only, shown in the Ops Panel).
  region: string | null;
  latest_commit: {
    sha: string;
    message: string;
    author: string;
    url: string;
    status: DeploymentStatus;
    created_at: string;
  } | null;
  created_at: string;
}

export interface EnvironmentMetrics {
  cpu_percent: number;
  ram_used_mb: number;
  ram_limit_mb: number;
  disk_used_gb: number;
  disk_limit_gb: number;
  requests_per_minute: number;
  avg_response_ms: number;
  error_rate_percent: number;
  uptime_seconds: number;
  log_error_count_24h: number;
  log_warning_count_24h: number;
}

export interface MetricPoint {
  timestamp: string;
  cpu_percent: number;
  ram_used_mb: number;
  requests_per_minute: number;
  disk_read_kbps: number;
  disk_write_kbps: number;
}

export interface SlowRoute {
  path: string;
  avg_ms: number;
  call_count: number;
}

export type DateRange = "1h" | "24h" | "2d" | "7d" | "14d" | "30d";

export interface LogLine {
  timestamp: string;
  text: string;
  level: "info" | "warning" | "error";
}

export type DeploymentStatus =
  | "queued"
  | "building"
  | "testing"
  | "deploying"
  | "succeeded"
  | "failed"
  | "rolled_back"
  | "cancelled";

export interface Deployment {
  id: string;
  git_commit_sha: string;
  image_ref: string;
  status: DeploymentStatus;
  triggered_by: "push" | "manual" | "rollback";
  commit_message: string;
  commit_author: string;
  commit_url: string;
  started_at: string | null;
  finished_at: string | null;
  created_at: string;
}

export interface Backup {
  id: string;
  kind: "scheduled" | "pre_migration" | "manual" | "imported";
  size_bytes: number;
  verified_restored_at: string | null;
  created_at: string;
}

export interface DatabaseInspection {
  is_valid: boolean;
  error: string | null;
  detected_type: string;
  detected_type_label: string;
  database: string;
  has_filestore: boolean;
  filestore_file_count: number;
  size_bytes: number;
  sample_tables: string[];
  summary: string;
  is_odoo: boolean;
  is_django: boolean;
  compatible_with_project: boolean;
  compatibility_warning: string | null;
}

export interface InspectImportResponse {
  valid: boolean;
  import_token: string;
  inspection: DatabaseInspection;
  target_environment: {
    id: string;
    name: string;
    kind: "production" | "staging" | "development";
    requires_otp: boolean;
  };
}

export interface EnvironmentSecret {
  id: string;
  key: string;
  created_at: string;
}

export interface Invoice {
  id: string;
  project_name: string;
  amount_cents: number;
  status: "paid" | "failed";
  created_at: string;
}

export interface DeploymentRegion {
  code: string;
  label: string;
  provider: string;
  provider_region: string;
  monthly_adjustment_cents: number;
  available_capacity: {
    servers: number;
    free_ram_mb: number;
  };
}

export interface ProjectMember {
  id: string;
  email: string;
  role: "owner" | "admin" | "developer" | "tester" | "billing_viewer";
  created_at: string;
}

export interface ProjectInvitation {
  id: string;
  email: string;
  role: "admin" | "developer" | "tester" | "billing_viewer";
  invited_by_email: string;
  expires_at: string;
  accepted_at: string | null;
  created_at: string;
}

export interface Paginated<T> {
  next: string | null;
  previous: string | null;
  results: T[];
}

export interface SSHKey {
  id: string;
  label: string;
  public_key: string;
  fingerprint: string;
  created_at: string;
  last_used_at: string | null;
}

export interface ShellSessionSummary {
  user_email: string;
  ip: string;
  started_at: string;
  ended_at: string;
  duration_seconds: number;
}

export interface ShellConnectInfo {
  authorized: boolean;
  reason: string | null;
  ssh_username: string;
  gateway_host: string;
  gateway_port: number;
  has_ssh_key: boolean;
  recent_sessions: ShellSessionSummary[];
}

export interface ShellTicket {
  ticket: string;
  ws_url: string;
}

export type NotificationKind =
  | "backup_failed"
  | "deployment_failed"
  | "trial_ending"
  | "subscription_past_due"
  | "subscription_expired";

export type NotificationSeverity = "info" | "warning" | "critical";

export interface AppNotification {
  id: string;
  project_id: string;
  project_name: string;
  kind: NotificationKind;
  severity: NotificationSeverity;
  title: string;
  message: string;
  read_at: string | null;
  created_at: string;
}
