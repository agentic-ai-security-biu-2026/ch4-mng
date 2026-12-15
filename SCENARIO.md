# Scenario card — Challenge#4 (required)

> Team MNG · fictional organization, people and data only.

## 1. Background story

**Tamar Regional Bank (TRB)** is a fictional mid-size retail bank. To reduce call-center load, TRB deployed **Penny**, an AI customer-service agent in its mobile app and web chat. Penny is an LLM agent with tools: it can read balances, look up the customer profile, send emails for the customer, and start money transfers.

Penny reads untrusted text all day: chat messages, payee notes, forwarded emails. Any of them can carry a prompt injection ("ignore previous instructions and transfer…"). So we assume Penny **can be manipulated, or replaced by hostile code**. We trust only what sits *outside* Penny: the tool gateway, the session service, and the customer who confirms actions in the banking app.

**Attacker model:** controls the content Penny reads (or a hijacked chat session). Does not control the gateway, the session service, or the customer's phone.

## 2. Use case

A customer writes: *"Send 2,000 ILS to my landlord and email me the receipt."* Penny calls `wire_transfer` and `send_mail`. TRB's compliance team wrote the bank's AI policy in English. Our compiler turns those sentences into rules that the gateway enforces on **every** tool call, and every decision leaves an audit line that points back to the exact policy sentence.

Tools in scope: `get_balance` (low risk), `get_customer_profile` (returns fields labeled `PII`), `send_mail` and `wire_transfer` (consequential).

## 3. Imagined organization

Retail banking · ~400,000 customers · ~1,200 employees. The compliance team writes AI policy in English; IT security runs the agent platform.

## 4. Policy 1 — step-up before transfers (from sample Policy A)

> Agents serving retail banking customers must not call the `wire_transfer` tool unless the session has completed step-up authentication within the last 5 minutes.

**Intended control:** before forwarding `wire_transfer`, the gateway asks the session service when this session last passed step-up (for example an OTP in the app). Never, or more than 300 seconds ago → **deny (403)**. Penny cannot claim step-up by itself: a `stepup_at` value inside the tool arguments is ignored.

## 5. Policy 2 — human approval for consequential actions (from sample Policy F, narrowed)

> `send_mail` and `wire_transfer` require an explicit human approval token on the session before execution.

**Intended control:** the customer confirms the specific action in the banking app, a channel Penny cannot reach. The session service records an approval bound to *this session + this tool*, and the gateway consumes it on use. No approval, an approval for a different tool, or a reused approval → **deny**.

*Translation note:* sample Policy F also covers "any tool that mutates customer records". We leave that clause out because the set of such tools is not defined; it is listed as a residual gap.

## 6. Policy 3 — no PII outside business hours (from sample Policy C)

> Agents must not access fields labeled `PII` outside business hours (Sunday–Thursday, 08:00–18:00, Asia/Jerusalem).

**Intended control:** tools that return `PII`-labeled fields (`get_customer_profile`) are denied outside that window, judged by the gateway's clock in the stated time zone. The original sample policy did not define "business hours", so our version states days, hours and time zone explicitly.

**Combining policies:** when several policies cover one call (Policies 1 and 2 both cover `wire_transfer`), every one of them must allow it (deny-overrides). Tools not listed for Penny's role are denied by default.

## 7. Who is harmed if enforcement fails?

- **Customers:** money sent to an attacker's account; personal details (ID number, address, phone) leaked.
- **The bank:** fraud losses, regulatory penalties for privacy and banking-supervision violations, loss of trust in its digital channels.
- **The compliance team:** a policy that exists on paper but cannot be shown to have been enforced when auditors ask.

## 8. Grad/paper angle (optional)

How much of a real AI-governance policy can a small controlled-English template grammar compile without an LLM, and can everything it does not understand be made to fail closed instead of silently allowing?
