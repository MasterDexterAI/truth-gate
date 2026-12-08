# Document set

18 OWASP documents, all CC BY-SA 4.0. `data/raw/` is git-ignored, so fetch them with:

```bash
cd data/raw
curl -fL -o owasp-asvs-4.0.3.pdf "https://github.com/OWASP/ASVS/raw/v4.0.3/4.0/OWASP%20Application%20Security%20Verification%20Standard%204.0.3-en.pdf"

B=https://raw.githubusercontent.com/OWASP/Top10/master/2021/docs/en
for f in A01_2021-Broken_Access_Control A02_2021-Cryptographic_Failures A03_2021-Injection \
         A04_2021-Insecure_Design A05_2021-Security_Misconfiguration \
         A06_2021-Vulnerable_and_Outdated_Components A07_2021-Identification_and_Authentication_Failures \
         A08_2021-Software_and_Data_Integrity_Failures A09_2021-Security_Logging_and_Monitoring_Failures \
         A10_2021-Server-Side_Request_Forgery_%28SSRF%29; do
  curl -fL -o "top10-$(echo "$f" | sed 's/%28//;s/%29//').md" "$B/$f.md"
done

C=https://cheatsheetseries.owasp.org/cheatsheets
for c in Password_Storage Session_Management Authentication Input_Validation \
         SQL_Injection_Prevention Cross_Site_Scripting_Prevention Forgot_Password; do
  curl -fL -o "cheatsheet-$c.html" "$C/${c}_Cheat_Sheet.html"
done
```

The Cheat Sheets are live pages and change over time; the eval set was written against the copies fetched on 2026-12-04.
