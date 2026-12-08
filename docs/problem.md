# PILOT: Problem

<!-- One paragraph. See docs/01-problem-statement.md, "Your PILOT: Problem paragraph". -->

Application developers and security reviewers need answers about secure-coding requirements (password storage, authentication, session handling, injection, SSRF) from 18 OWASP documents: the Application Security Verification Standard 4.0.3 (one 71-page PDF made mostly of requirement tables), the 10 OWASP Top 10 2021 category pages (Markdown) and 7 OWASP Cheat Sheets (HTML). Today they search the OWASP sites or ask a general chatbot. Search cannot connect a requirement ID in the ASVS to the matching Cheat Sheet guidance, and chatbots mix up ASVS versions or invent precise-sounding numbers. For example, when asked "How many failed logins should trigger an account lockout?", a chatbot confidently says "5", but the documents only describe the lockout threshold as something to configure and never give a number. A wrong answer here means a team ships a control that fails an audit, or skips one it believes is optional. Truth Gate should answer only from these documents, cite the exact passage (with the ASVS requirement ID or Cheat Sheet section) for every claim, and refuse when the documents do not state the specific value, version or recommendation being asked for.

## Document set

| Source | Format | Files | Licence |
|---|---|---|---|
| [OWASP ASVS 4.0.3](https://github.com/OWASP/ASVS/tree/v4.0.3/4.0) | PDF | 1 (71 pages) | CC BY-SA 4.0 |
| [OWASP Top 10 2021](https://github.com/OWASP/Top10/tree/master/2021/docs/en) | Markdown | 10 (A01 to A10) | CC BY-SA 4.0 |
| [OWASP Cheat Sheet Series](https://cheatsheetseries.owasp.org/) | HTML | 7 (Authentication, Cross Site Scripting Prevention, Forgot Password, Input Validation, Password Storage, Session Management, SQL Injection Prevention) | CC BY-SA 4.0 |

Downloaded on 2026-12-04 into `data/raw/` (git-ignored). To fetch them again, see `data/README.md`.
