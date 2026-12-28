# One-time Google setup (about 5 minutes)

The widget reads your calendars through Google's official Calendar API (read-only).
Google needs you to create a small "OAuth client" for it.

1. Go to https://console.cloud.google.com/ and sign in with the Google account that holds your
   course calendars (your college account).
2. Top bar -> project picker -> **New project** -> name it `ClassWidget` -> Create.
3. Menu -> **APIs & Services -> Library** -> search **Google Calendar API** -> **Enable**.
4. **APIs & Services -> OAuth consent screen** (or "Google Auth Platform"):
   - User type: **Internal** if offered (works for college Workspace accounts), otherwise **External**.
   - App name `ClassWidget`, your email for support/contact. Save.
   - If External: under *Audience* add your own email as a **Test user**.
5. **APIs & Services -> Credentials -> Create credentials -> OAuth client ID**
   - Application type: **Desktop app** -> Create -> **Download JSON**.
6. Rename the downloaded file to `credentials.json` and put it in `dist\` next to `ClassWidget.exe`.
7. Start `ClassWidget.exe` (or right-click the widget -> Sign in with Google). Your browser opens;
   approve "See your calendars (read-only)". Done - it stays signed in (`token.json`).

If step 1-5 shows "Contact your administrator" or you can't create a project, the college admin has
restricted Cloud Console / third-party apps on that account. Tell Claude and use the
schedule-file route instead.
