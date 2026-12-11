JECRC | SOFTWARE ENGINEERING PRACTICAL
Library Management System
Experiment 1 implementation companion

RUN ON WINDOWS
Extract the whole ZIP into a writable folder. Install Python 3.9 or newer
if needed. Double-click START_WINDOWS.bat. If your browser does not open,
visit http://127.0.0.1:8000. Keep the terminal open while presenting.
Alternative: open a terminal in the extracted folder and run python app.py.
Uses Python's standard library. No pip packages or internet needed.
Stop with Ctrl+C. Data remains in library.db beside app.py.

DEMO ACCOUNTS
Username        Role
admin           Administration, policies, directory, audit and staff tools
librarian       Cataloguing, issue/return, payments and reports
student         Personal loans, renewals, holds, notifications and card
faculty         Borrower account for faculty
All four initial passwords: Library@123

THREE-MINUTE PRACTICAL
1. Search "Algorithms" in the public catalogue. Point out that book IDs
   identify titles and copy IDs identify physical items.
2. Sign in as student. Under My account reserve Introduction to Algorithms.
3. Sign out. Sign in as librarian. Issue copy 2 to student. The reservation
   clears and the new loan shows a due date. Renew this loan once.
4. Return loan 1. On the first day it is three days late at Rs 2/day, so
   the system charges Rs 6. Collect the balance and show the receipt in
   activity notifications. On later days the fine changes automatically.
5. Open Reports. Show the cash total and download the circulation CSV.
6. If asked, sign in as admin and change the loan period in Administration.
Inventory also supports new titles and extra copies with shelf and source.
Use a fresh extracted folder for a fresh demo. Keep an existing database
for assessment. To back it up, stop the app and copy library.db.

IMPLEMENTATION AND VIVA
The browser submits HTML forms to a local Python HTTP server. The server
checks the session, role and form token before executing parameterized SQL.
SQLite stores users, bibliographic titles, copies, loans, holds, policies
and timestamped activity. The HTML is generated on the server.
One title can have many copies. One copy can have many historical loans,
and a unique index permits just one active loan per copy. Holds use ticket
order. Issue and hold removal commit together. A member can renew once if
the loan is current and no reservation is waiting. Returns calculate
max(0, days late) times the configured daily rate. Each closed loan can
produce one full cash payment with its own receipt reference.
Run python test_demo.py for the automated workflow test using temporary data.

SRS COVERAGE AND LIMITS
This is a local single-branch practical implementation of the supplied
web-based LMS specification. Core demonstrations cover registration,
role-based login, title/copy search, inventory intake, shelving, circulation,
reservation queue, cash fines, member activity, library card details,
summary reporting, print-to-PDF, CSV export and administrator policy.
SQLite substitutes for the SRS production MySQL environment. Alerts appear
inside the app. Payment recording is local. Extended procurement/budgets,
refunds/waivers, account lifecycle management, branches, reservation expiry,
scheduled reminders, external email/SMS, RFID, gateway payments and
production hosting/security/performance targets are outside this demo.
