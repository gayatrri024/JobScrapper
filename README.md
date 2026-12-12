# Job Alert

Type the companies you want. Each day you get:

- the jobs they **posted today** that fit your role and experience, with the **Apply** link
- LinkedIn searches for **people at that company** to ask for a referral: alumni from your college, people in your role, and recruiters

Apply on day one, not three weeks later.

It runs on your own computer. You don't need an account or to install anything except Python.

## 0. Get this folder

On the GitHub page, click the green **Code** button, then **Download ZIP**, and unzip it. If you use git, you can also run `git clone` on the repository link instead.

**Shortcut:** if you use an AI coding assistant that runs on your computer, such as Claude Code or Codex, open this folder in it and say **"set this up for me"**. It asks you the questions in chat and does the rest. A chatbot in your browser can't do this, because it can't run anything on your computer.

## 1. Install Python (skip if you have it)

- **Windows:** download it from [python.org/downloads](https://www.python.org/downloads/). In the installer, **tick "Add python.exe to PATH"**.
- **Mac:** Python is usually already there. If not, download it from [python.org/downloads](https://www.python.org/downloads/).

## 2. Start it

- **Windows:** double-click **`Job Alert (Windows).bat`**
- **Mac:** double-click **`Job Alert (Mac).command`**. If your Mac blocks it ("unidentified developer" or "can't be opened"), open **System Settings → Privacy & Security**, scroll down and click **Open Anyway**. On older macOS, right-click the file and choose **Open** instead. Or skip the file: open Terminal in this folder and type `python3 job_alert.py`.

The first time, it asks 7 quick questions:

1. What role do you want (software, data/ML, DevOps, QA, product, hardware)?
2. Your experience (internship, fresher, 1-3 years...)
3. Cities (just press Enter for anywhere in India)
4. Your college (used to find alumni)
5. Companies, e.g. `Google, Amazon, NVIDIA, JPMorgan, Swiggy`
6. Phone alerts (optional)
7. Check automatically every 30 minutes? (say yes)

Then your browser opens a page with today's jobs, each with an **Apply** button and **referral** buttons.

**After that:** double-click the same file any time to see today's jobs. If you said yes to question 7, your computer also checks every 30 minutes while it's on and pops up an alert when a new job appears.

## Getting a referral

Each company has buttons that open LinkedIn searches:

- **Alumni from your college** who work there. These are your best bet.
- **People in your role** at that company
- **Recruiters** at that company

Pick 2 or 3 people. Send a short connection note: who you are, the exact job link, and one line on why you fit. Do it the same day the job is posted.

## Which companies work?

About 95 companies are built in, including Google, Amazon, NVIDIA, Salesforce, Adobe, Intel, JPMorgan, Oracle, PayPal, Visa, Cisco, Mastercard, Target, Stripe, Databricks, Swiggy, PhonePe, Razorpay, Meesho, CRED and Paytm. The full list is in `companies.json`.

For a company that isn't built in, type its name anyway. The script looks for its job board on its own and asks you to confirm. If it still can't find it, it asks you to paste one job link from the company's careers site. You only do that once.

Some companies, like Microsoft, Meta, Apple, Flipkart and Uber, run job sites this script can't read. For those you still get the careers-page link and the LinkedIn referral buttons.

## More commands (optional)

On a Mac, type `python3`. On Windows, type `python`. Run these from this folder:

| Command | What it does |
|---|---|
| `python3 job_alert.py search Akamai --exp fresher` | One-off search for any company |
| `python3 job_alert.py today --days 7` | Jobs from the past week instead of today |
| `python3 job_alert.py add Rubrik, Zscaler` | Watch more companies |
| `python3 job_alert.py find Zepto` | Look up a company that isn't built in |
| `python3 job_alert.py add Zepto --url <job link>` | Watch it using a job link from its careers site |
| `python3 job_alert.py remove Rubrik` | Stop watching a company |
| `python3 job_alert.py setup` | Change your role, experience, cities or college |
| `python3 job_alert.py setup --role 1 --exp fresher --loc india --college "NIT Trichy" --companies "Google, Amazon" --background yes` | All the setup answers in one line |
| `python3 job_alert.py uninstall` | Stop the background checks |
| `python3 job_alert.py test-notify` | Send yourself a test alert |

Use quotes or commas for names with spaces: `search "Goldman Sachs"`.

## Good to know

- Your settings and alerts are saved in a folder called `.job-alert` in your home folder. Every alert you've received is listed, with links, in `.job-alert/alerts.html`.
- "Posted today" means roughly the last 24 hours. Some sites only give the date, so you may also see jobs from yesterday.
- **Workday** (used by NVIDIA, Walmart, Adobe and others) stops answering for a while if it gets too many requests from one internet connection. The script waits a few seconds between requests. If Workday still says "slow down", the script tries again at the next check, usually within the hour. The more Workday companies you watch, the more likely this is.
- The experience filter reads job titles and lines like "3+ years of experience". It isn't perfect, so if a job looks close, open it.
- On a Mac, if alerts don't pop up, allow notifications for **Script Editor** in System Settings > Notifications.

---

### For whoever shares this with students

- To add or fix a company, edit `companies.json`. Use `url` for a job-board link, `urls` for several job sites, or `careers` alone for a site that can't be read.
- Every copy of the script downloads `companies.json` from this GitHub repository once a day (`DIRECTORY_URL` near the top of `job_alert.py`). So when you push a change to `companies.json`, students get it automatically, without downloading again.
- Supported job sites: Workday, Greenhouse, Lever, Ashby, SmartRecruiters, Oracle Recruiting, Amazon and Google.
