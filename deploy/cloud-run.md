# Deploying Hat Tricks to Cloud Run

This is the hosted setup from the spec: Cloud Run for the app, Neon Postgres
for the data, a Cloud Storage bucket for the photos, and
`hat-tricks.cupchinski.com` pointed at it by a CNAME on Cloudflare.

Run every command below with `gcloud` signed in to the account that owns the
project. Set these shell variables first and the rest can be copied as written.

```sh
PROJECT=hat-tricks            # your project id
REGION=us-west1               # see "The custom domain" for why
REPO=hat-tricks               # Artifact Registry repository
BUCKET=hat-tricks-photos      # must be globally unique
SERVICE=hat-tricks
SA=hat-tricks-run             # service account name

gcloud config set project "$PROJECT"
```

## 1. Turn on the APIs

`cloudbuild.googleapis.com` is not in the spec's list, but `gcloud builds
submit` does not work without it.

```sh
gcloud services enable \
  run.googleapis.com \
  artifactregistry.googleapis.com \
  cloudbuild.googleapis.com \
  secretmanager.googleapis.com \
  storage.googleapis.com
```

## 2. Artifact Registry

```sh
gcloud artifacts repositories create "$REPO" \
  --repository-format=docker \
  --location="$REGION" \
  --description="Hat Tricks container images"
```

## 3. The photo bucket

Uniform access and public access prevention are both on. The app serves every
photo itself at `/photos/<id>.jpg`, so nothing needs to read the bucket
directly.

```sh
gcloud storage buckets create "gs://$BUCKET" \
  --location="$REGION" \
  --uniform-bucket-level-access \
  --public-access-prevention
```

## 4. The service account

```sh
gcloud iam service-accounts create "$SA" \
  --display-name="Hat Tricks Cloud Run service"

SA_EMAIL="$SA@$PROJECT.iam.gserviceaccount.com"

gcloud storage buckets add-iam-policy-binding "gs://$BUCKET" \
  --member="serviceAccount:$SA_EMAIL" \
  --role=roles/storage.objectUser
```

## 5. The secrets

Create the Neon connection string, the admin token and the Flask signing key.
Generate the last two rather than choosing them by hand.

```sh
printf '%s' 'postgres://USER:PASSWORD@HOST/DB?sslmode=require' \
  | gcloud secrets create hat-tricks-database-url --data-file=-

python3 -c 'import secrets; print(secrets.token_urlsafe(32), end="")' \
  | gcloud secrets create hat-tricks-admin-token --data-file=-

python3 -c 'import secrets; print(secrets.token_hex(32), end="")' \
  | gcloud secrets create hat-tricks-secret-key --data-file=-
```

The app also wants an Anthropic API key, which it uses to check mid-selfie
claims against the victim's photo. Create it from a key made in the Anthropic
console. Without this secret the app runs as before and every mid-selfie claim
waits for the victim to confirm it.

```sh
printf '%s' 'sk-ant-...' \
  | gcloud secrets create anthropic-api-key --data-file=-
```

```sh
for SECRET in hat-tricks-database-url hat-tricks-admin-token hat-tricks-secret-key \
  anthropic-api-key; do
  gcloud secrets add-iam-policy-binding "$SECRET" \
    --member="serviceAccount:$SA_EMAIL" \
    --role=roles/secretmanager.secretAccessor
done
```

Read the admin token back when you need to sign in:

```sh
gcloud secrets versions access latest --secret=hat-tricks-admin-token
```

To replace a secret later, add a version and redeploy so the new revision picks
it up. Rotating `hat-tricks-admin-token` signs every admin out, because the
session stores a hash of the token.

```sh
printf '%s' 'NEW VALUE' | gcloud secrets versions add hat-tricks-admin-token --data-file=-
```

## 6. Build the image

Run this from the repository root, where the `Dockerfile` is.

```sh
IMAGE="$REGION-docker.pkg.dev/$PROJECT/$REPO/$SERVICE"
gcloud builds submit --tag "$IMAGE:$(date +%Y%m%d-%H%M%S)" .
```

Keep the tag you used; the deploy command needs it. `:latest` also works, but a
dated tag makes it clear which image a revision is running.

## 7. Deploy

```sh
gcloud run deploy "$SERVICE" \
  --image="$IMAGE:TAG" \
  --region="$REGION" \
  --service-account="$SA_EMAIL" \
  --set-env-vars="APP_ENV=production,HAT_TRICKS_PHOTOS_BUCKET=$BUCKET" \
  --set-secrets="DATABASE_URL=hat-tricks-database-url:latest,HAT_TRICKS_ADMIN_TOKEN=hat-tricks-admin-token:latest,SECRET_KEY=hat-tricks-secret-key:latest,ANTHROPIC_API_KEY=anthropic-api-key:latest" \
  --allow-unauthenticated \
  --max-instances=3 \
  --memory=1Gi \
  --concurrency=8
```

`APP_ENV=production` turns off the preview query parameters and makes the app
refuse to start without `SECRET_KEY`. The container listens on `$PORT`, which
Cloud Run sets, and runs one gunicorn worker with eight threads.
`--concurrency=8` matches those eight threads, so Cloud Run sends an instance
no more requests than it has threads for. `--memory=1Gi` leaves room for
decoding photos, which the app does at most two at a time per instance.

To pin the schedule outside the database, add it to the environment variables.
The admin editor then shows it read only.

```sh
--set-env-vars="APP_ENV=production,HAT_TRICKS_PHOTOS_BUCKET=$BUCKET,HAT_TRICKS_SCHEDULE=[{\"start\":\"...\",\"end\":\"...\",\"hats\":[\"wizard\"]}]"
```

The app creates its tables on an empty database the first time it runs. It does
not migrate tables made by the TypeScript app, so point it at a new Neon
database rather than the old one.

## Storage without a database

The game data can be kept in a Cloud Storage bucket instead of Postgres. Set
`HAT_TRICKS_DATA_BUCKET` to a bucket name and leave `DATABASE_URL` unset. The
app then keeps every person, steal and the schedule in one JSON object in that
bucket, named `hat-tricks.json` unless `HAT_TRICKS_DATA_OBJECT` gives another
name. The code for this is in `hat_tricks/store/gcs_json.py`, and the README
describes the same choice. Every request reads the whole object, which is fine
for one event's worth of steals. If `DATABASE_URL` is also set, the app uses
Postgres and ignores the bucket.

The bucket can be the photo bucket from step 3. Photos are stored under the
`photos/` prefix, so the two do not collide. The service account needs
`roles/storage.objectUser` on the bucket, which step 4 already grants for the
photo bucket. For a separate bucket, grant it there too:

```sh
gcloud storage buckets add-iam-policy-binding "gs://$DATA_BUCKET" \
  --member="serviceAccount:$SA_EMAIL" \
  --role=roles/storage.objectUser
```

With this setup the Neon secret is not needed. Skip `hat-tricks-database-url`
in step 5, and deploy with the bucket in the environment and without
`DATABASE_URL` in the secrets:

```sh
--set-env-vars="APP_ENV=production,HAT_TRICKS_PHOTOS_BUCKET=$BUCKET,HAT_TRICKS_DATA_BUCKET=$BUCKET" \
--set-secrets="HAT_TRICKS_ADMIN_TOKEN=hat-tricks-admin-token:latest,SECRET_KEY=hat-tricks-secret-key:latest,ANTHROPIC_API_KEY=anthropic-api-key:latest"
```

In production, one of `DATABASE_URL` and `HAT_TRICKS_DATA_BUCKET` must be
set. With neither, the app falls back to a SQLite file on the container's own
disk, and Cloud Run loses that file whenever the instance stops.

## Automatic deploys

Every push to `main` runs `.github/workflows/ci.yml`: the tests, then the same
build and deploy as steps 6 and 7 above, with the image tagged by the commit.
GitHub authenticates to the project through Workload Identity Federation (pool
`github`, provider `github-oidc`, limited to the `jkopczyn/hat-tricks`
repository) as the service account `hat-tricks-deploy`, so no key is stored in
GitHub. Pull requests run the tests only. The manual steps remain for the first
deployment and for changing anything other than the image, such as env vars or
secrets, which the workflow leaves as they are.

## 8. The custom domain

Cloud Run domain mappings are a preview feature and work in ten regions:
`asia-east1`, `asia-northeast1`, `asia-southeast1`, `europe-north1`,
`europe-west1`, `europe-west4`, `us-central1`, `us-east1`, `us-east4` and
`us-west1`. `us-west1` is the closest of those to the Pacific players, which is
why `REGION` is set to it above. Google's own documentation says the mapping is
not recommended for production because of added latency, and points to a global
external Application Load Balancer instead. The mapping is enough for a single
event. Set up the load balancer if the added latency turns out to matter.

Verify the base domain once, then map the subdomain:

```sh
gcloud domains list-user-verified
gcloud domains verify cupchinski.com        # only if it is not listed

gcloud beta run domain-mappings create \
  --service="$SERVICE" \
  --domain=hat-tricks.cupchinski.com \
  --region="$REGION"

gcloud beta run domain-mappings describe \
  --domain=hat-tricks.cupchinski.com \
  --region="$REGION"
```

The `describe` output names the DNS record to add. For a subdomain it is a
CNAME to `ghs.googlehosted.com.`. In Cloudflare, add it on `cupchinski.com`:

- Type: CNAME
- Name: `hat-tricks`
- Target: the value `describe` printed
- Proxy status: **DNS only** (grey cloud)

The proxy has to stay off. Google issues the TLS certificate for the name and
cannot do that through Cloudflare's proxy. Certificates usually appear within
about fifteen minutes and can take up to a day.

## 9. Logs

```sh
gcloud run services logs tail "$SERVICE" --region="$REGION"
gcloud run services logs read "$SERVICE" --region="$REGION" --limit=200
```

A schedule that will not parse is logged as `hat_schedule: <message>` and the
public page treats the schedule as empty, so that message is worth watching for
after a schedule change.

## 10. Rolling back

List the revisions, then send all traffic to the one that worked.

```sh
gcloud run revisions list --service="$SERVICE" --region="$REGION"
gcloud run services update-traffic "$SERVICE" \
  --region="$REGION" \
  --to-revisions=REVISION_NAME=100
```

To go back to following the newest revision afterwards:

```sh
gcloud run services update-traffic "$SERVICE" --region="$REGION" --to-latest
```

A rollback changes the code only. It does not undo schedule or steal changes,
which are in Neon, or photos, which are in the bucket.
