# Google Form Lead Scoring Workflow

n8n workflow that watches a Google Sheet for new survey responses, scores each lead, and writes results to the local SQLite database.

## Workflow Nodes

```
Google Sheets Trigger → Parse Form Response → Calculate Lead Score → Insert Subscriber → Is Hot Lead?
                                                                                            ├── YES → Insert Hot Lead → Hot Lead Created
                                                                                            └── NO  → Warm/Cold Lead Done
```

## Scoring Formula (max: 85)

| Criteria | Points |
|----------|--------|
| Owns home | +30 |
| Planning improvements (Yes) | +25 |
| High-value improvement type (hvac, solar, roofing, landscaping) | +20 (capped) |
| Business owner | +10 |

- **Hot lead**: score >= 50
- **Warm lead**: score >= 30

## Setup

### 1. Import the Workflow

1. Open n8n at `http://localhost:5678`
2. Go to **Workflows** > **Add workflow** > **Import from file**
3. Select `workflows/google_form_lead_scoring.json`

### 2. Configure Google Sheets Credentials

1. In n8n, go to **Settings** > **Credentials** > **Add credential**
2. Search for **Google Sheets OAuth2 API**
3. Follow the setup:
   - Go to [Google Cloud Console](https://console.cloud.google.com)
   - Enable the **Google Sheets API**
   - Create OAuth2 credentials (or use existing service account)
   - Add the redirect URI from n8n
   - Paste Client ID and Client Secret into n8n
   - Click **Sign in with Google** to authorize
4. Back in the workflow, click the **Google Sheets Trigger** node
5. Select your credential from the dropdown
6. Verify the Sheet ID is: `1ZeqsgXJW7CeJ5WFQR5pT_iXEX_WDpHrTY7IUoSS81O4`

### 3. Verify Database Path

The workflow writes to `~/local-newsletter/data/newsletter.db`. If your database is in a different location, update the `sqlite3` path in both Execute Command nodes:

- **Insert Subscriber** node
- **Insert Hot Lead** node

### 4. Activate the Workflow

1. Click **Save** in the workflow editor
2. Toggle the **Active** switch (top right) to ON
3. The trigger polls every minute for new form responses

## Testing

### Submit a Test Response

1. Fill out your Google Form with test data:
   - Area: Fresno
   - Own or Rent: Own
   - Planning Improvements: Yes
   - Improvement Types: HVAC, Solar
   - Business Owner: No
2. Expected score: 30 (own) + 25 (planning) + 20 (high-value) = **75 (hot lead)**

### Verify Results

```bash
# Check subscribers table
sqlite3 ~/local-newsletter/data/newsletter.db "SELECT email, lead_score, lead_status FROM subscribers WHERE source='google_form_survey';"

# Check hot leads
sqlite3 ~/local-newsletter/data/newsletter.db "SELECT email, lead_score, service_interest, status FROM hot_leads ORDER BY created_at DESC LIMIT 5;"
```

### Check n8n Execution Log

1. In n8n, click **Executions** (left sidebar)
2. Find the latest execution of "Google Form Lead Scoring"
3. Click to see the data flow through each node

## Expected Google Form Columns

The Parse node expects these columns in order:

| Index | Column | Example Values |
|-------|--------|---------------|
| 0 | Timestamp | 1/27/2026 10:30:00 |
| 1 | Email | subscriber@example.com |
| 2 | Area | Fresno / Clovis / Madera / Other |
| 3 | Own or Rent | Own / Rent |
| 4 | Years in Home | Less than 1 / 1-5 years / 5+ years |
| 5 | Income Bracket | Under $50k / $50-75k / $75-100k / etc. |
| 6 | Planning Improvements | Yes / No / Maybe |
| 7 | Improvement Types | HVAC, Solar, Roofing, Landscaping |
| 8 | Business Owner | Yes / No |
| 9 | Service Discovery | Referrals / Google / Social / Mailers |

The parser also handles header-based column matching, so the exact question text in your form doesn't need to match exactly.

## Troubleshooting

**"Permission denied" on sqlite3 command**
- Ensure n8n has access to `~/local-newsletter/data/newsletter.db`
- If running n8n in Docker, mount the data directory as a volume

**No new rows detected**
- Check that the Google Sheets credential is connected and authorized
- Verify the Sheet ID matches your form's linked spreadsheet
- The trigger polls every minute; wait at least 60 seconds after submitting

**Score is always 0**
- Check the form response values in the n8n execution log
- Ensure your form answer choices match the expected values (Own/Rent, Yes/No/Maybe)
