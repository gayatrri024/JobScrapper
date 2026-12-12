# Instructions for AI assistants

This folder is **Job Alert**, a Python script students run on their own computer. It shows jobs posted in the last 24 hours at the companies they pick, with apply links and LinkedIn searches for referrals. It needs Python 3.8+ and nothing else.

If the student asks you to set it up, install it, or "get it working", follow the steps below. Run commands from this folder. Don't change the code to do this.

## Which command to use

- Mac or Linux: `python3 job_alert.py ...`
- Windows: `py -3 job_alert.py ...`, or `python job_alert.py ...` if `py` isn't found

First check the version with `python3 --version` (Windows: `py -3 --version`). If Python is missing or older than 3.8, tell the student to install it from https://www.python.org/downloads/ and stop. On Windows, tell them to tick "Add python.exe to PATH" in the installer.

## Setup steps

1. **Ask the student these questions in one message.** Show the defaults.
   - Role: 1 Software engineering, 2 Data / ML / AI, 3 DevOps / Cloud / SRE / Security, 4 QA / Testing, 5 Product / Business / Analyst, 6 Hardware / VLSI / Embedded. They can pick several (e.g. `1,2`) or give their own keywords. Default: 1.
   - Experience: `intern`, `fresher` (0-1 year), `1-3`, `3-6`, `6+` or `any`. Default: fresher.
   - Cities, comma separated. `india` means anywhere in India; `anywhere` means no filter. Default: india.
   - College name. It's used only to build LinkedIn alumni searches. Optional.
   - Companies, comma separated.
   - Should it check every 30 minutes in the background and pop up alerts? Default: yes.

2. **Look up each company that might not be built in:**
   `python3 job_alert.py find "Company A, Company B"`
   - "built in": nothing to do.
   - "possible match": show the student the example jobs and ask whether it's the right company. Different companies often share a name. If they say yes, run the `add ... --url` command it prints.
   - "no job board found": ask the student for one job link from that company's careers site (open a job, click Apply, copy the address bar). Then run `python3 job_alert.py add "Company" --url "<link>"`. If they don't have one, skip it. They still get LinkedIn links for that company.

3. **Run setup in one line** with the built-in companies:
   ```
   python3 job_alert.py setup --role 1 --exp fresher --loc india --college "College Name" --companies "Google, Amazon, NVIDIA" --background yes
   ```
   This saves their answers and turns on the background checks if they said yes. It then prints today's jobs and opens them in the browser.

4. **Tell the student how to use it:**
   - To see today's jobs, double-click `Job Alert (Mac).command` or `Job Alert (Windows).bat`, or run `python3 job_alert.py`.
   - Every alert, with links, is saved in `~/.job-alert/alerts.html`.
   - To change their answers later, run `python3 job_alert.py setup` again.

## Useful commands

| Command | What it does |
|---|---|
| `python3 job_alert.py today --days 7 --no-open` | Jobs from the past week, printed only |
| `python3 job_alert.py search "Company" --exp fresher --days 3` | One-off search, saves nothing |
| `python3 job_alert.py companies` | Companies being watched |
| `python3 job_alert.py remove "Company"` | Stop watching a company |
| `python3 job_alert.py test-notify` | Send a test desktop alert |
| `python3 job_alert.py uninstall` | Turn off the background checks |

Settings and history live in `~/.job-alert/` (`config.json`, `state.json`, `log.txt`).

## Don'ts

- Don't scrape LinkedIn or collect people's details. The script only builds LinkedIn search links that the student opens while signed in.
- Don't lower `WORKDAY_GAP` or set checks more often than every 30 minutes. Workday (used by NVIDIA, Walmart, Adobe and others) blocks connections that send too many requests, for about 30-40 minutes.
- Don't edit `companies.json` unless the student asks. Use `add --url` for their own companies.
- If a company says "Workday asked us to slow down", that's temporary. It retries at the next check.
