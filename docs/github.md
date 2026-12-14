# Putting the code on GitHub (private repository)

The repository is prepared on this PC. Claude does not access your GitHub
account, so you do these steps yourself.

## 1. Create an empty private repository

1. Sign in at github.com with the account Channel One will own the code under
   (ideally an organisation account, not a personal one).
2. Click **New repository**, name it `channel-one-store` and choose **Private**.
3. Do **not** add a README, .gitignore or licence, because the repository already has them.

## 2. Connect and push

```powershell
cd E:\zsn\channel-one-store
git remote add origin https://github.com/<account>/channel-one-store.git
git push -u origin main
```

Git opens a browser window so you can sign in to GitHub (Git Credential Manager).

## 3. Before every push, check that nothing secret is included

```powershell
git status          # .env must NOT be listed
git ls-files | Select-String -Pattern "\.env$|\.xlsx$|\.dump$"   # must print nothing
```

The pre-commit hooks already block Excel files and scan for secrets, but a
second look costs nothing.

## 4. Recommended GitHub settings

- **Settings → Branches:** protect `main` so that changes need a pull request.
- **Settings → Code security:** turn on secret scanning and Dependabot alerts.
- Only add collaborators who need access.
