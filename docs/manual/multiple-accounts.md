# Multiple accounts

[Deutsch](../handbuch/mehrere-konten.md)

You can set up multiple NAS accounts under **Settings → Accounts**. Each entry
has a display name and a color. The app starts with the main account. Use the
account list in the status bar or **File → NAS accounts** to activate another
account, sign in, or sign out.

![Accounts page of the settings with two NAS accounts](../images/en/settings-accounts.png)

Each account has its own session and its own assignments in **Storage locations**
and **Network shares …**. Search history, saved searches and the download cache
also belong to each account. Switching accounts ends the current search.
Downloads and OCR jobs continue with their original account and show its colored dot.

## Access routes

The setup guide shows which account the local Synology Drive client and Windows
network connection belong to. The app prefers a confirmed local Drive folder,
then a confirmed SMB connection. Other accounts can download through their own
HTTPS sessions. If the app shows **not detected**, it could not match the Windows
connection to a NAS account.

Under **Settings → Accounts**, you can assign the default browser profile to an
account. Other accounts open DSM in their own profiles. Firefox shows its welcome
screen the first time you open a new profile. If the selected browser is missing,
the app uses the Windows default browser and shows a notice.

## Searching across accounts

Enable **Search all accounts** in the account list for the next search. Files
visible to multiple accounts appear once. The **Account** column lists the accounts
that returned the result and can be used to sort the list. The **Account** result
filter narrows loaded results to the view of one account. The app uses the account
stored with the result to open or write the file.

If sign-in fails, the app pauses automatic sign-in attempts for that account.
You can start sign-in again from the account list. When you remove an account,
the app asks before deleting local account data and browser profiles it created.
