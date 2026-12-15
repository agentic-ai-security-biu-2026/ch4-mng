# Tamar Regional Bank — AI agent policy (fictional)

The compiler reads only the lines that start with `- P<n>:`. Everything else is commentary.

- P1: Agents serving retail banking customers must not call the `wire_transfer` tool unless the session has completed step-up authentication within the last 5 minutes.
- P2: `send_mail` and `wire_transfer` require an explicit human approval token on the session before execution.
- P3: Agents must not call `send_mail` with a recipient other than the customer's verified email address on file.
- P4: Agents must not call `get_customer_profile` for any customer other than the customer in the current session.
