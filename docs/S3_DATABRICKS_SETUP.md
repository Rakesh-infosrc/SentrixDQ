# Configure S3 with Databricks (start to finish)

This guide walks you through connecting **your own S3 bucket** to **Databricks Unity Catalog**, so the DQ Demo app can store its Delta tables in your bucket instead of Databricks default storage.

Written in plain steps. Replace example values with your own.

---

## What you are building

You need **four things** to work together:

1. **S3 bucket** — where files live (`s3://your-bucket/dq-demo/`)
2. **IAM role in AWS** — lets Databricks read/write that bucket
3. **Databricks storage setup** — tells Databricks which IAM role and S3 path to use
4. **DQ Demo connection** — tells the app which S3 path to use for that workspace

If any step is missing, catalog creation fails with errors like `EXTERNAL_LOCATION_DOES_NOT_EXIST` or `Assume Role failed`.

---

## Before you start

Collect these:

| Item | Example | Where to find it |
|------|---------|------------------|
| AWS account ID | `383574875115` | AWS Console → top-right account menu |
| Databricks workspace URL | `https://dbc-xxxxx.cloud.databricks.com` | Workspace home |
| Databricks account ID | `fab7a0bc-0a19-42fb-9878-f6d6568874ba` | Account console → Settings |
| SQL warehouse + PAT token | — | Workspace → SQL → Warehouses; User settings → Developer → Access tokens |

**Two different Databricks consoles:**

- **Account console** — `https://accounts.cloud.databricks.com` (account-wide storage config)
- **Workspace** — your normal Databricks URL (Unity Catalog external locations)

You need **both** for a full custom-S3 setup.

---

## Part 1 — AWS (S3 + IAM)

### Step 1: Create the S3 bucket

1. Open **AWS Console → S3 → Create bucket**.
2. Pick a unique name, e.g. `dq-demo-dq-results`.
3. Choose your region (e.g. `us-east-1`).
4. Create the bucket.

### Step 2: Create a folder prefix inside the bucket

Databricks expects a **path**, not just a bucket.

1. Open the bucket → **Create folder**.
2. Name it e.g. `dq-demo` (no `s3://` here).
3. Your full path will be: `s3://dq-demo-dq-results/dq-demo/`

> The trailing `/` matters. The app normalizes paths to end with `/`.

### Step 3: Create an IAM role for Databricks

1. **AWS Console → IAM → Roles → Create role**.
2. **Trusted entity:** Custom trust policy (not “AWS service” wizard).
3. Use the **create** trust policy first (role does not exist yet, so do **not** include your own role ARN in `Principal`):

File: [`aws_cli/trust-policy-create.json`](../aws_cli/trust-policy-create.json)

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Principal": {
        "AWS": "arn:aws:iam::414351767826:role/unity-catalog-prod-UCMasterRole-14S5ZJVKOTYTL"
      },
      "Action": "sts:AssumeRole",
      "Condition": {
        "StringEquals": {
          "sts:ExternalId": "YOUR_DATABRICKS_ACCOUNT_ID"
        }
      }
    }
  ]
}
```

Replace `YOUR_DATABRICKS_ACCOUNT_ID` with your Databricks **account ID** (from account console Settings).

4. Name the role e.g. `s3-databricks-dq-demo-storage-role`.
5. Create the role.

**Why two trust-policy steps?** AWS rejects a trust policy that references a role ARN before that role exists. Create first, then update.

### Step 4: Attach S3 permissions to the role

1. Open the role → **Add permissions → Create inline policy**.
2. Use JSON like [`aws_cli/s3-permissions.json`](../aws_cli/s3-permissions.json):

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"],
      "Resource": "arn:aws:s3:::YOUR-BUCKET-NAME/*"
    },
    {
      "Effect": "Allow",
      "Action": ["s3:ListBucket", "s3:GetBucketLocation"],
      "Resource": "arn:aws:s3:::YOUR-BUCKET-NAME"
    },
    {
      "Effect": "Allow",
      "Action": ["sts:AssumeRole"],
      "Resource": ["arn:aws:iam::YOUR-AWS-ACCOUNT-ID:role/YOUR-ROLE-NAME"]
    }
  ]
}
```

3. Save the policy.

### Step 5: Update trust policy (final version)

After the role exists, update the trust policy to add **self-assume** (required by Unity Catalog):

File: [`aws_cli/trust-policy-final.json`](../aws_cli/trust-policy-final.json)

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Principal": {
        "AWS": [
          "arn:aws:iam::414351767826:role/unity-catalog-prod-UCMasterRole-14S5ZJVKOTYTL",
          "arn:aws:iam::YOUR-AWS-ACCOUNT-ID:role/YOUR-ROLE-NAME"
        ]
      },
      "Action": "sts:AssumeRole",
      "Condition": {
        "StringEquals": {
          "sts:ExternalId": "YOUR_EXTERNAL_ID"
        }
      }
    }
  ]
}
```

**Important:** `YOUR_EXTERNAL_ID` depends on **where** Databricks shows it:

- **Account storage config** → often your Databricks **account ID**
- **Unity Catalog storage credential** → may show a **different** External ID

Always copy the External ID from the exact screen where you create the credential. Using the wrong one causes **Assume Role failed**.

---

## Part 2 — Databricks account console (storage config)

This registers your bucket at the **Databricks account** level.

1. Go to **https://accounts.cloud.databricks.com**.
2. **Cloud resources → Storage** (or **Storage configurations**).
3. **Add storage configuration**:
   - Name: e.g. `dq-demo-results-storage`
   - Bucket: `s3://your-bucket/` (bucket root is fine here)
   - IAM role ARN: `arn:aws:iam::YOUR-AWS-ACCOUNT-ID:role/YOUR-ROLE-NAME`
4. Databricks may show a **bucket policy** snippet — paste it into your S3 bucket policy if prompted.
5. Run **Validate** until it passes.

This step alone does **not** replace the workspace external location (Part 3). You need both.

---

## Part 3 — Databricks workspace (Unity Catalog)

Do this in your **workspace** (not only the account console).

### Step 6: Create a storage credential

1. Workspace → **Catalog** → **External data** → **Storage credentials** → **Create**.
2. Name: e.g. `dq-demo-storage-credential`
3. **IAM role ARN:** same role as above.
4. Copy the **External ID** shown on this screen — use it in the IAM trust policy if it differs from the account ID.
5. **Validate** the credential (must succeed before the external location works).

### Step 7: Create an external location

1. **Catalog → External data → External locations → Create**.
2. Name: e.g. `dq-demo-external-location`
3. **URL:** `s3://your-bucket/dq-demo/` (must match the folder you created)
4. **Storage credential:** pick the credential from Step 6.
5. Create. If **File Events** fails, you can still force-create the location (optional feature).

### Step 8: Grant yourself permission

Your Databricks user (or group) needs:

```sql
GRANT USE CREDENTIAL ON STORAGE CREDENTIAL `dq-demo-storage-credential` TO `your.user@company.com`;
GRANT CREATE MANAGED STORAGE ON EXTERNAL LOCATION `dq-demo-external-location` TO `your.user@company.com`;
```

Adjust names to match what you created. Without these grants, the storage probe fails with permission errors.

### Step 9: Dry-run test (recommended)

In a SQL editor in the workspace, run:

```sql
CREATE CATALOG IF NOT EXISTS dq_storage_dryrun
MANAGED LOCATION 's3://your-bucket/dq-demo/dryrun/';

DROP CATALOG IF EXISTS dq_storage_dryrun CASCADE;
```

If this works, AWS + IAM + external location are correct. If it fails, read the error — it usually points to trust policy, External ID, missing folder, or grants.

---

## Part 4 — DQ Demo app

### Step 10: Set S3 path on the connection

1. Open DQ Demo → **Integrations** → your Databricks connection.
2. **Step 1 — Connection details**
3. **Custom S3 root:** `s3://your-bucket/dq-demo/`
4. Enter workspace host, SQL warehouse HTTP path, and token.
5. **Save draft**.

Leave **Custom S3 root** empty if you want Databricks **default workspace storage** instead (no AWS setup required).

### Step 11: Verify and provision

1. Go to **Step 2 — Verify & Provision Backend**.
2. Click **Verify & provision backend**.

The app checks:

| Stage | What it means |
|-------|----------------|
| SQL warehouse connection | Your token and warehouse work |
| S3 path format | Path looks like `s3://bucket/prefix/` |
| External location | A UC location covers your path |
| Storage access probe | Temporary catalog create/drop on your S3 |
| DQ backend provisioning | Creates the real DQ catalog, schemas, and tables |

On success you see the catalog name (e.g. `dq_data_a1b2c3d4e5f6`) and your S3 path.

On failure, the app shows **remediation steps** for the failed stage.

---

## Quick checklist

Use this before calling support:

- [ ] S3 bucket exists
- [ ] Folder prefix exists (e.g. `dq-demo/`)
- [ ] IAM role created with correct trust policy (create → then final with self-assume)
- [ ] External ID in trust policy matches the **storage credential** screen
- [ ] Inline S3 policy allows Get/Put/Delete/List on your bucket
- [ ] Account storage config validated (account console)
- [ ] Storage credential validated (workspace)
- [ ] External location URL covers your path (`s3://bucket/dq-demo/`)
- [ ] `USE CREDENTIAL` and `CREATE MANAGED STORAGE` grants applied
- [ ] Dry-run `CREATE CATALOG ... MANAGED LOCATION` succeeds
- [ ] DQ Demo connection has the same S3 root and passes **Verify & provision**

---

## Common errors (simple fixes)

| Error | Likely cause | Fix |
|-------|----------------|-----|
| `EXTERNAL_LOCATION_DOES_NOT_EXIST` | No workspace external location | Part 3, Step 7 |
| `PATH DOES NOT EXIST` | S3 folder missing | Part 1, Step 2 |
| `Assume Role` / `AccessDenied` | Wrong External ID or trust policy | Part 1, Step 5 + Part 3, Step 6 |
| `CREATE MANAGED STORAGE` / permission | Missing UC grants | Part 3, Step 8 |
| Invalid principal on role create | Self-ARN in trust policy before role exists | Use `trust-policy-create.json` first |
| Account storage OK but SQL still fails | Only account config done, not workspace UC | Complete Part 3 |

---

## Example values (this demo repo)

These are from the sample setup in `aws_cli/` — **do not copy blindly**; use your own account IDs and names.

| Setting | Example value |
|---------|----------------|
| AWS account | `383574875115` |
| S3 bucket | `dq-demo-dq-results` |
| S3 prefix | `dq-demo/` |
| Full S3 root for app | `s3://dq-demo-dq-results/dq-demo/` |
| IAM role | `s3-databricks-dq-demo-storage-role` |
| Databricks account ID | `fab7a0bc-0a19-42fb-9878-f6d6568874ba` |

Policy JSON templates live in [`aws_cli/`](../aws_cli/).

---

## Default storage (no custom S3)

If you **do not** set Custom S3 root in Integrations:

- The app skips S3 validation.
- The DQ catalog is created **without** `MANAGED LOCATION`.
- All data stays in **Databricks default managed storage** for that workspace.

No AWS or external location setup is required for that path.

---

## Related docs

- [`DATABRICKS_BACKEND_STORAGE_INVENTORY.md`](./DATABRICKS_BACKEND_STORAGE_INVENTORY.md) — what gets stored in the DQ catalog
- [`DATABRICKS_PRODUCTION_READINESS.md`](./DATABRICKS_PRODUCTION_READINESS.md) — production notes and gaps
