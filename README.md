# Appeal Desk

A private English Telegram bot for Instagram cases on India's [Grievance Appellate Committee portal](https://gac.gov.in/). Send one username and an album. The bot reads the screenshots on your server, drafts four appeal fields and makes two PDFs. The included browser helper can fill matching fields and attach both files in your signed-in GAC session.

You check the evidence, handle sign-in and declarations, and submit each appeal. The bot does not file on Meta, read email, handle login codes, track GAC orders or guarantee reinstatement. Automatic Instagram visibility checks need a supported API connection. You can prepare documents and record filing and recovery times without it.

## Start on Windows with Railway

1. In Telegram, open [@BotFather](https://t.me/BotFather), send `/newbot` and create a **new** bot. Keep the token private. Use one Telegram bot per deployment.
2. Extract this ZIP. You need [Node.js 22 or newer](https://nodejs.org/) with npm and a [Railway account](https://railway.com/). Hosting and storage may cost money.
3. Double-click **DEPLOY-RAILWAY.cmd**. On macOS or Linux, open a terminal in the extracted folder and run `node deploy.mjs`.
4. Type `DEPLOY` if you want to create a new project. Sign in to Railway when prompted. Paste the token into the hidden local prompt. Press Enter at the ID prompt to receive a one-time pairing link. Open it privately, tap **Start** in Telegram and confirm the matching user ID in the terminal. You can also supply your numeric Telegram user ID directly.
5. The wizard runs the Railway CLI through npx, creates a single Docker worker, mounts a persistent volume at `/data`, sets the two bot variables and queues the build. Check the Railway deployment logs. Once the worker starts, message your bot with `/start`.
6. Add the optional Instagram settings below in the service's Variables tab, then redeploy. You can close your PC once the worker is running.

The wizard is for initial setup. If creation begins and a later step fails, check for the existing project and volume before retrying. The wizard prints the linked staging folder. Keep your extracted source for updates. Use `node deploy.mjs --check` to check the local package without provisioning anything.

## First case

1. Open the bot in a private chat and send the exact handle, for example `@sample_account`. Sending the same handle again opens the saved case. Use `/cases` to switch. For an existing GAC appeal, skip document generation and use `/filed` with the real time.
2. Send photos or image files showing the **original Meta grievance, its acknowledgement and ticket, any response, and the Instagram disablement notice**. Include full dates by expanding the email details. Keep each album to one account. A first-photo caption with the handle can also select the case.
3. Check `/images`, the dates, policy and every ticket digit. The bot uses English OCR, so you may need to correct a screenshot label or type missing details. A ban notice alone does not establish a grievance. An acknowledgement confirms receipt only.
4. Send `/text` for a draft. Use `/build`, read the English preview and tap **Generate my files** when the facts are accurate. Download the two PDFs and the GAC.json file for that handle. Review legibility and all pages.
5. Use the browser helper below. After the portal confirms submission, send `/filed` and tap **Filed just now**, or record the actual date, time and appeal number. A PDF or a Meta reference alone does not start tracking.

Use only accounts you own or are authorized to assist with. The draft is in the account holder's voice. The appropriate appellant should check and submit it. Use the correct identity and evidence for each case. Keep the Meta grievance number distinct from the GAC appeal number.

Check the [GAC instructions](https://gac.gov.in/) and [official FAQ](https://gac.gov.in/CMSData/FAQS) before filing. The portal describes a 30-day window from receiving the grievance officer's decision and a separate route after 30 days without a response. The bot does not determine eligibility or extend a deadline. A reply declining to help through the chosen channel is still a reply. Avoid duplicate appeals.

### Correct the text or images

Send `/edit` for help, or send any of the lines below in one message. These are **fictional examples**. Replace them with the original facts and omit anything that does not apply.

```text
ticket S-1234567890123456
complaint 08/04/2023
reply 09/04/2023
disabled 07/04/2023
policy Account Integrity
review yes
response closed
note The notice did not identify which restriction applied to my account.
```

- Dates use DD/MM/YYYY or YYYY-MM-DD. The complaint date is when you contacted Meta's grievance officer. The reply date is for that grievance. The disabled date comes from the Instagram notice.
- `review yes` means the in-app appeal was rejected with no further review option. Other choices are `no` and `unknown`.
- `response closed` means Meta declined this channel. Use `upheld` for a decision affirming the action, `other` for another response, or `none` only when no reply was received. To clear a value send the field and a dash, e.g. `reply -`.
- Optional fields include `name`, `contact` for the officer's other contact details, `note` for factual context, `followers` and `ig_id`. Use `category page` only if the original form actually recorded Page/Group Access. The draft will acknowledge that mismatch.
- The bot accepts up to 14 JPG, PNG or WebP screenshots per case, each up to 10 MB and 20 megapixels. A caption of `receipt`, `complaint`, `reply` or `notice` sets the type. Leave the type off mixed albums because one caption can apply to the whole album.
- Use the ID in `/images`, e.g. `/image 3` to view, `/image 3 notice` to relabel or `/image 3 delete` to remove. Check and correct previously extracted facts after changes. The bot tries to flag conflicting tickets and handles. It cannot identify every wrong screenshot.

### Fill the GAC form

**Chrome or Edge on desktop** — Open `chrome://extensions` or `edge://extensions`, enable Developer mode and choose **Load unpacked**. Select the extracted **browser** folder containing manifest.json. Reload GAC. You can also obtain a separate browser ZIP from `/helper`.

**iPhone** — Use `/helper` to get AppealDesk.user.js. Add it to a compatible Safari userscript manager and allow it only on the GAC site. Open GAC in Safari, outside the Telegram browser. Safari support depends on the extension and device. If file selection fails, use Telegram's PDFs and `/text` directly.

1. Save the correct handle's GAC.json file locally. It contains the text and both PDFs. Treat it as private. Use only a file from your own bot.
2. Sign in to [GAC](https://gac.gov.in/) yourself. Choose the correct appellant, English form, Instagram intermediary and applicable appeal options. Complete personal fields on the portal.
3. Open **Appeal Desk** and **Choose GAC.json**. Verify the handle, ticket, dates and contents. Click **Fill and attach both PDFs** only when ready. Some sites start uploading as soon as a file is selected.
4. Check the portal's confirmations for both filenames. If fields are missed, use the helper's copy controls. If an upload fails, use the portal's file picker. Never upload the JSON as evidence. The helper only selects files in recognized inputs and cannot independently verify server acceptance.
5. Read all declarations and complete any CAPTCHA or OTP directly on the portal. Submit once and save your GAC acknowledgement. For another case, open a fresh form and check the appellant again. Clearing the helper leaves existing portal fields intact.

| GAC upload | Download | Contents |
|---|---|---|
| Complaint and decision, up to 4 MB | handle-Complaint.pdf | Summary, receipt, complaint and reply screenshots supplied |
| Other relevant information, up to 1 MB | handle-Statement.pdf | Supporting statement and any Instagram notice screenshots |

## Track the outcome

All times use India Standard Time. These examples illustrate command syntax.

| Message | Result |
|---|---|
| `/filed 2023-04-10 10:27 #55/2023` | Record the actual GAC time and optional reference, then begin checks |
| `/status` or `/cases` | View the current case or switch accounts |
| `/check` | Request a profile lookup when configured |
| `/pause` and `/resume` | Pause or resume monitoring |
| `/remind 12` or `/remind 0` | Schedule a manual check every 12 hours or turn reminders off |
| `/recovered` | Confirm that you can log in and use the account now |
| `/recovered 2023-04-11 12:35 12800` | Enter actual recovery time and an optional follower count |
| `/delete` | Confirm deletion of the selected case from this worker |

### Automatic Instagram checks

Enable [Meta Business Discovery](https://developers.facebook.com/documentation/instagram-platform/instagram-graph-api/reference/ig-user/business_discovery) in your authorized Meta app using the Instagram API with Facebook Login. Set the following on the worker and redeploy.

- `IG_USER_ID` is the numeric Instagram account ID of the active professional account making the lookup. The target is a different account, selected in Telegram.
- `IG_ACCESS_TOKEN` is the Facebook user access token authorized for that account. Meta documents `instagram_basic`, `instagram_manage_insights` and `pages_read_engagement`, plus `ads_read` or `ads_management` if the Page role came through Business Manager. Renew expired tokens in the host's secret settings.
- `GRAPH_VERSION` defaults to `v27.0`. Use a supported version for the app. `CHECK_SECONDS` defaults to 600 with a minimum of 180. Rate limits and network failures can delay a check.

The API covers eligible Business and Creator profiles. Ordinary personal, private or age-restricted profiles may be unverifiable. For these, use `/remind 12`, open the included Instagram profile link and confirm access yourself. You can send `followers 12800` with an actual count. Without API settings, manual tracking is available.

On the first positive match after filing, the bot reports the profile link, follower count when available, filing time, first detection time and elapsed time. Checks stop for confirmation. A visible username may have changed owners or already been visible. Supply `ig_id` with a known ID from the same API to check it. Only mark a recovery after testing access. Detection time is an observation, and the bot cannot know the exact instant Instagram lifted a restriction. Check GAC orders separately in Appellant Login.

**Optional integration** — If you already operate an authorized profile lookup service, `PROFILE_API_URL` overrides Meta. It receives an HTTPS GET with a username query parameter and optional bearer `PROFILE_API_KEY`. Only configure a trusted service because it receives the handles. A positive result requires HTTP 200 and JSON like `{"active":true,"username":"sample_account","id":"1234","followers_count":2200}`. No provider is bundled.

## Other deployment options

Run one replica with a persistent disk at **/data**. Telegram long polling requires outbound HTTPS. There is no public web server or incoming port.

- **Render** — Push the extracted folder contents to a private Git repository with render.yaml at the root. Create a Blueprint from it, set `BOT_TOKEN` and `OWNER_IDS`, review the paid worker and disk configuration, then deploy. The supplied Blueprint requests a Starter background worker and a 1 GB disk. See [Render workers](https://render.com/docs/background-workers) and [persistent disks](https://render.com/docs/disks).
- **Railway dashboard** — Deploy the same private repository using its Dockerfile. Set the bot variables and mount a persistent volume at /data. Keep one replica. See [Railway volumes](https://docs.railway.com/volumes).
- **Docker Compose on a VPS** — Copy .env.example to .env, set the variables privately and run `docker compose up -d --build` from this directory. Use `docker compose logs --tail=50` to check startup. The named volume keeps the database between restarts.

`OWNER_IDS` accepts comma-separated numeric Telegram user IDs. Each user has separate cases. For manual setup, an empty allowlist allows only ID discovery. Send `/id` privately, put the number into the host settings, then restart. A phone number or Telegram handle will not work. If a new bot is silent, check the token, running worker, allowlist and whether another instance or webhook is consuming updates.

## Privacy and tests

Telegram receives messages and files. OCR runs locally on the Docker worker without an external AI service. The SQLite volume stores account information and screenshots. Restrict access to the host and backups. The hourly cleanup removes screenshots after `KEEP_DAYS` days (default 14, range 1 to 90). Text and case history remain until deletion. Delete chat copies, local downloads and backups separately when appropriate. Never send passwords, OTPs, recovery codes or private chats to the bot.

For local development on Linux use Python 3.12, Tesseract with English data and DejaVu fonts. The test suite uses synthetic evidence, simulated Telegram and profile responses, and an isolated form. It never submits an appeal.

```sh
python -m pip install -r requirements-test.txt
python -m unittest discover -v
python -m playwright install chromium
python -m tests.browser_smoke
python -m tests.batch_demo
```

The browser test also accepts CHROMIUM_BIN pointing to an existing Chromium executable. The batch test times only local OCR and PDF preparation. Live services, portal changes, hardware and internet speed affect real use.
