# Calling with Doocti: setup and day-to-day process

This guide covers connecting the Boss Brand CRM to **Doocti** (Tevatel's cloud
telephony) so RMs can claim website enquiries and call customers from the CRM,
with every call logged and recorded.

You can try everything today with the built-in **simulator** (section 6) while
you wait for your Doocti account and API details.

---

## 1. How a call works

```
 RM clicks "Call" on a customer profile
        │
        ▼
 CRM ──(1) click-to-call API request──────────────▶ Doocti
        agent number, customer number, caller ID, our reference
                                                  │
                         (2) Leg A: rings the RM's phone
                                                  │  RM picks up
                         (3) Leg B: dials the customer, shows your caller ID
                                                  │  both connected, call recorded
                                                  ▼
 CRM ◀─(4) webhook: status / CDR / recording link ── Doocti
        │
        ▼
 Call log updated live → RM logs the outcome + schedules a follow-up
```

- **Leg A** is the RM's phone. It can be a mobile, a desk phone or a Doocti
  softphone, whichever number Doocti has registered for that agent.
- **Leg B** is the customer. They see your **caller ID (CLI)**, never the RM's
  personal number.
- **Webhook:** Doocti tells the CRM what happened (ringing, answered, no answer,
  busy, talk time, recording link) by calling a URL on the CRM.
- **Matching:** the CRM matches each webhook to the right call using the
  reference it sent in step 1, or Doocti's own call ID.
- **Incoming calls:** these arrive through the same webhook. A missed incoming
  call from a claimed customer automatically creates a "call back" task for
  their RM.

---

## 2. What to ask Doocti for

Doocti doesn't publish its API documentation publicly; it shares it with
account holders. Send Doocti support this list and keep the answers handy for
section 4.

**Account and numbers**
1. A business account with the KYC documents they need (GST, company PAN,
   authorised signatory).
2. One or more **DID / virtual numbers** to use as caller ID. Ask:
   - Which number series is right for calling people who **enquired on our
     website** (service follow-up calls)?
   - What applies if we ever make promotional calls to people who did not
     enquire?
   - Do we need TRAI DLT / DND scrubbing for either case?
3. Optional: a toll-free or virtual number for **incoming** calls, routed to our
   RMs.

**Click-to-call API**

4. The **API document** or Postman collection for click-to-call / originate.
5. The **endpoint URL** and **HTTP method** (POST or GET).
6. Whether the body is JSON or form fields.
7. The exact **parameter names** for:
   - the agent number or agent ID,
   - the customer number,
   - the caller ID / DID / campaign,
   - a custom field that is echoed back in webhooks (often called `uui`,
     `custom`, `crm_ref` or similar). **This one matters most** because it lets
     the CRM match every event to the right call.
8. **Authentication:** an API token or key, and the header it goes in (for
   example `Authorization: Bearer …` or `x-api-key`).
9. The **number format** they expect: `98xxxxxxxx`, `098xxxxxxxx`,
   `9198xxxxxxxx` or `+9198xxxxxxxx`.
10. The **response format**, and which field holds their call ID.

**Webhooks / CDR push**

11. Can they **push call events and the final CDR** to our URL? Which events
    (ringing, answered, hang-up)? Do they also cover incoming calls?
12. The **field names** in that push: call ID, the echoed custom field,
    status/disposition, agent status, start/answer/end time, duration, talk
    time (billsec), recording URL, hang-up cause, direction.
13. The **status values** they send (for example `ANSWERED`, `NO ANSWER`,
    `BUSY`, `FAILED`, `CANCEL`).
14. **Recording links:** are they public, signed URLs that expire, or do they
    need the API token? How long are recordings kept?
15. **Source IP ranges** for webhooks, in case we want to allow-list them.

---

## 3. Set things up in the Doocti panel

Menu names differ between Doocti versions. Your Doocti onboarding contact can
point you to each screen.

1. **Numbers / DID:** confirm the caller ID numbers on your account. Note each
   number exactly; you'll enter them in the CRM in step 5.
2. **Users / agents:** create one agent per RM, using the RM's **mobile number**
   (or softphone extension). This is the phone Doocti rings first. Note each
   agent's ID if Doocti uses IDs.
3. **Campaign / queue for click-to-call:** create an outbound campaign or
   queue. Attach the caller ID number and the agents.
4. **Call recording:** turn it on for the campaign. Add a short announcement
   ("this call may be recorded for quality and training") if your process
   needs one.
5. **Incoming routing (optional):** point your inbound number at an IVR or
   queue that rings the RMs. Enable the same webhook for incoming calls so they
   appear in the CRM.
6. **API access:** generate the API token and note the click-to-call URL.
7. **Webhook / CDR push URL:** paste the address shown in the CRM under
   **Calling → Numbers & agents → Webhook URL for Doocti**. It looks like:

   ```
   https://crm.yourdomain.com/calling/webhook/doocti?token=YOUR_LONG_RANDOM_TOKEN
   ```

   - **Public address:** this must be the CRM's public `https://` address, not
     `127.0.0.1`.
   - **Token:** if Doocti can send custom headers, you can put the token in an
     `X-Webhook-Token` header instead of the URL.

---

## 4. Configure the CRM (`.env`)

Add these to `.env` locally, and to the Cloud Run environment / secrets in
production. Restart the app after changing them.

```bash
# --- Calling ---------------------------------------------------------------
CALL_PROVIDER=doocti                 # "simulator" until Doocti is live
CRM_PUBLIC_URL=https://crm.yourdomain.com   # used to show the webhook URL correctly

# Click-to-call request (fill from Doocti's API document)
DOOCTI_C2C_URL=https://<doocti-host>/<click-to-call-path>
DOOCTI_C2C_METHOD=POST               # POST or GET
DOOCTI_C2C_BODY_FORMAT=json          # json | form | query
DOOCTI_C2C_PARAMS={"agent_number":"{agent}","customer_number":"{customer}","caller_id":"{cli}","reference":"{ref}"}
DOOCTI_API_TOKEN=<token from Doocti>
DOOCTI_AUTH_HEADER=Authorization     # e.g. Authorization or x-api-key
DOOCTI_AUTH_PREFIX="Bearer "         # "" if the header is just the token
DOOCTI_CALL_ID_FIELD=call_id         # where their call id is in the response, e.g. data.call_id
DOOCTI_NUMBER_FORMAT=10              # 10 | 0 | 91 | +91
DOOCTI_TIMEOUT=10

# Webhooks
DOOCTI_WEBHOOK_TOKEN=<long random string>   # python -c "import secrets; print(secrets.token_urlsafe(32))"
DOOCTI_RECORDING_PROXY=true          # stream recordings through the CRM (keeps links/token private)

# Optional: only if Doocti's names differ from the built-in guesses
# DOOCTI_WEBHOOK_FIELDS={"ref":["custom_field"],"talk":["talk_duration"],"recording":["record_link"]}
# DOOCTI_STATUS_MAP={"CUSTOMER_HANGUP":"cancelled","AGENT_REJECT":"agent-missed"}

# Queue rules
CALL_MAX_ATTEMPTS=3                  # retries of unanswered calls before the queue gives up
CALL_RETRY_GAP_MINUTES=120           # wait between retries
CALL_TIMEZONE=Asia/Kolkata
```

### The `DOOCTI_C2C_PARAMS` template

Write Doocti's parameter names on the left. The CRM fills in the placeholders:

| Placeholder | Filled with |
| --- | --- |
| `{agent}` | The RM's phone (leg A), in `DOOCTI_NUMBER_FORMAT` |
| `{customer}` | The customer's phone (leg B) |
| `{cli}` | The caller ID chosen for the call |
| `{ref}` | The CRM's call reference. **Map it to the field Doocti echoes back in webhooks** |
| `{agent_id}` | The "Doocti user / extension id" on the RM's agent profile |
| `{campaign}` | The "Doocti campaign / DID id" on the caller ID number |
| `{token}` | `DOOCTI_API_TOKEN`, for APIs that want the token as a parameter |

Placeholders also work inside `DOOCTI_C2C_URL`, for example
`https://host/api/c2c?token={token}`.

For example, suppose Doocti's document says:

```
POST https://api.example-doocti/v1/click2call
Header: Authorization: Bearer <token>
Body: {"agent": "9876543210", "number": "9123456789", "did": "8047XXXXXX", "uui": "anything"}
Response: {"status": "success", "data": {"call_id": "abc123"}}
```

Then set:

```bash
DOOCTI_C2C_URL=https://api.example-doocti/v1/click2call
DOOCTI_C2C_PARAMS={"agent":"{agent}","number":"{customer}","did":"{cli}","uui":"{ref}"}
DOOCTI_CALL_ID_FIELD=data.call_id
DOOCTI_NUMBER_FORMAT=10
```

### Webhook fields

Without any configuration the CRM already recognises the common names:

| Meaning | Names recognised |
| --- | --- |
| Our reference | `reference`, `ref`, `crm_ref`, `custom`, `custom_field`, `uui`, `unique_ref`, `extra` |
| Doocti call ID | `call_id`, `callid`, `uniqueid`, `unique_id`, `call_uuid`, `uuid`, `id` |
| Status | `status`, `call_status`, `disposition`, `dialstatus`, `event` |
| Agent leg status | `agent_status`, `agent_dialstatus`, `leg_a_status` |
| Talk time | `talk_time`, `billsec`, `talk_duration`, `conversation_duration` |
| Recording | `recording_url`, `recording`, `record_url`, `recordingfile` |
| Times | `start_time`, `answer_time`, `end_time` (Unix seconds, `YYYY-MM-DD HH:MM:SS`, or `DD-MM-YYYY HH:MM:SS`) |

- **Body formats:** JSON, form posts and query-string GETs all work. One level
  of nesting (for example `{"data": {...}}`) is unwrapped automatically.
- **Durations:** these can be seconds or `hh:mm:ss`.
- **Statuses:** these map to `completed`, `no-answer`, `busy`, `agent-missed`,
  `failed` and `cancelled`. If the RM's leg isn't answered, the call counts as
  *RM didn't answer*, not as a customer attempt.

If Doocti uses a name that isn't in this table, add it with
`DOOCTI_WEBHOOK_FIELDS` or `DOOCTI_STATUS_MAP`.

---

## 5. Add numbers and RMs in the CRM

Under **Calling → Numbers & agents** (admin only):

1. **Caller ID numbers → Add**
   - Enter each Doocti DID exactly as allotted, and give it a label such as
     "Sales line".
   - Mark one as **Default**.
   - Fill **Doocti campaign / DID id** only if your API uses `{campaign}`.
2. **Calling agents → Add**, once per RM:
   - **CRM user:** the RM's login.
   - **RM phone:** the same number the RM is registered with as an agent in
     Doocti. Doocti rings this first.
   - **Doocti user / extension id:** only if your API uses `{agent_id}`.
   - **Caller ID:** leave it on the company default, or pick a number per RM.
3. **Check the provider card** at the top of the page. It should say
   **Doocti · live**, and the webhook URL should start with `https://`.

Any CRM user with role `admin`, `manager` or `staff` can work customers. Only
users with a calling agent profile can press **Call**.

---

## 6. Test before going live

**With the simulator** (`CALL_PROVIDER=simulator`, the default):

1. Optional: `./venv/bin/python -m flask --app run.py calls-demo` loads a month
   of sample RMs, customers and calls (local only, never production; remove it
   with `calls-demo --remove`).
2. Open a customer and press **Call**. On the call page, use the **Simulator**
   buttons to play each result: RM picked up, customer answered, no answer,
   busy, RM didn't pick up.
3. Each button goes through the same webhook code Doocti will use. Check the
   call log, the recording player, the queue and the dashboard.

**With Doocti** (`CALL_PROVIDER=doocti`):

1. Add yourself as an agent with your own mobile, and create a test customer
   with a second phone you have.
2. Press **Call**. Your mobile should ring first; pick up, and the second phone
   rings showing the caller ID.
3. Talk for a few seconds, then hang up.
4. Open the call. It should show **Connected**, the talk time and a recording
   (the recording can take a minute to appear).
5. Open **Numbers & agents → Latest webhook events** and expand the event. This
   is exactly what Doocti sent. If a field isn't picked up (no talk time, no
   recording, or "No matching call"), add its name to `DOOCTI_WEBHOOK_FIELDS`
   and repeat.
6. Try a no-answer and a busy number, and a call where you don't pick up your
   own phone. Each should end in the right status.
7. Call your inbound number from the customer phone and miss it. A *missed
   call* follow-up should appear in the RM's queue.

---

## 7. Production checklist

- [ ] `./venv/bin/python -m flask --app run.py calls-init` run once against the
      production database. It creates the `call_*` tables and imports existing
      leads, enquiries and sign-ups as customers.
- [ ] **Do not** run `calls-demo` on production.
- [ ] `CALL_PROVIDER=doocti`, `DOOCTI_*`, `DOOCTI_WEBHOOK_TOKEN` and
      `CRM_PUBLIC_URL` set as Cloud Run secrets or environment variables.
- [ ] The webhook URL in Doocti is the `https://` one shown in the CRM, with
      the token.
- [ ] One test call per caller ID, and one test call per RM.
- [ ] Recording announcement and retention period agreed with Doocti.
- [ ] RMs know that **Do not call** must be set when a customer asks.

---

## 8. Day-to-day process

### RM
1. **Claim:** go to **Calling → Claim customers**. New quote requests, contact
   enquiries, website sign-ups and unknown incoming callers appear here.
   - The phone number is masked until someone claims the customer.
   - The first RM to press **Claim** gets the customer.
   - Repeat enquiries from the same phone or email join the existing customer.
     If an RM already owns that customer, the new enquiry goes to them
     (flagged *New enquiry*).
2. **Work the queue:** go to **Calling → My call queue** and press
   **Call next**. The queue is ordered like this:
   1. Overdue callbacks and missed incoming calls.
   2. New enquiries, and claimed customers not called yet.
   3. Callbacks due later today.
   4. Retries of unanswered calls. These come after `CALL_RETRY_GAP_MINUTES`,
      up to `CALL_MAX_ATTEMPTS`.
3. **During the call:** the call page shows the live status (RM phone ringing →
   on call → ended). Type notes while you talk.
4. **After the call:**
   - Pick an **outcome** (interested, callback, quote requested, converted, not
     interested, wrong number…).
   - Update the **customer stage**.
   - Set the next **follow-up**, using the quick buttons: in 1 hour, tomorrow
     11 AM, in 3 days.
   - Saving also closes the callback you were working on.
5. **Customer profile:** shows every quote (the website's orders) with its
   product lines, every enquiry, the full call history with recordings, and the
   follow-ups.

### Manager / admin
- **Calling dashboard:** filter by period and RM. It shows:
  - customers claimed,
  - call attempts,
  - connected calls and connect rate,
  - talk time (total and average),
  - follow-ups done and overdue,
  - incoming and missed calls,
  - conversions,
  - calls with no outcome logged.
- **Reassign:** on any customer profile, or straight from the claim board with
  *Assign to…*.
- **Call log:** filter by RM, status, outcome or date, play recordings, and
  **Export CSV**.
- **Access:**
  - Staff RMs only see their own customers and calls.
  - Managers and admins see everyone.
  - Only admins can change numbers and agents.

### What the dashboard counts

| Metric | Definition |
| --- | --- |
| Customers claimed | Customers whose claim time falls in the period |
| Call attempts | Outgoing calls started in the period, including ones that failed |
| Connected | Calls (in or out) where the customer was connected (`completed`) |
| Connect rate | Connected ÷ all calls in the period |
| Talk time | Sum of the customer-connected time (not ring time) |
| Follow-ups done | Closed in the period |
| Follow-ups overdue | Open and past due, right now |
| Outcome not logged | Finished outgoing calls with no outcome saved |

---

## 9. Troubleshooting

| Symptom | Likely cause / fix |
| --- | --- |
| "Doocti returned HTTP 401/403" | Wrong token or auth header. Check `DOOCTI_API_TOKEN`, `DOOCTI_AUTH_HEADER` and `DOOCTI_AUTH_PREFIX`. |
| "Doocti refused the call: …" | Doocti's message is shown as-is. It is usually a parameter name, number format or agent not registered. |
| RM's phone never rings | The agent number in the CRM isn't the one registered in Doocti, or `DOOCTI_NUMBER_FORMAT` is wrong. |
| Call stays on "Ringing" | No webhook arrived. Check the webhook URL in Doocti (https, token), then **Latest webhook events**. Use **Mark as ended** for stuck calls. |
| Webhook events say "No matching call" | Doocti doesn't echo our reference. Map `{ref}` to the field Doocti echoes, or make sure `DOOCTI_CALL_ID_FIELD` reads their call ID from the response. |
| Webhook returns 403 | Token missing or wrong in the URL or the `X-Webhook-Token` header. |
| No talk time or recording | Add Doocti's field names with `DOOCTI_WEBHOOK_FIELDS`. |
| Wrong status (e.g. answered shows as failed) | Add the value to `DOOCTI_STATUS_MAP`. |
| Recording won't play | The link needs auth: keep `DOOCTI_RECORDING_PROXY=true` and the token set. Or the recording isn't ready yet; retry in a minute. |
| Webhook URL shows `http://` | Set `CRM_PUBLIC_URL`. |

---

## 10. Where things live in the code

| Path | What |
| --- | --- |
| `app/calling/provider.py` | Doocti request builder, webhook parsing, status mapping |
| `app/calling/services.py` | Claiming, syncing leads/enquiries, placing calls, applying webhooks, queue, dashboard |
| `app/calling/models.py` | `call_customers`, `call_customer_sources`, `call_logs`, `call_events`, `call_followups`, `call_agents`, `call_cli_numbers` |
| `app/calling/views/` | One blueprint per screen; `webhook.py` is the only route without login (token-checked) |
| `app/templates/calling/` | Screens |
