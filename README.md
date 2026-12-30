[Project LIMSELN.txt](https://github.com/user-attachments/files/30976133/Project.LIMSELN.txt)
Project LIMS/ELN

Appearance: choose a colour in the user menu to theme the sidebar and main app.
The preference is saved per user in the current browser and device.

## Temperature and humidity logbook import

The importer reads the `Logboek` worksheet from
`L:\R&D\Quality Control\Logboek & Tool Temp. & RH%.xlsx` only when an
authorized user clicks the import button on the temperature and humidity
page under Grafieken. It does not import automatically at startup or when Excel is
saved. The existing workbook's large formatted range makes each import take
some time. The workbook is never modified.

Readings are identified by their date and time. Changed values are updated;
readings removed from Excel remain in the database with
`present_in_source = false` and are marked present again if restored. Date and
time edits are treated as removal of the old reading and addition of a new one.
Duplicate timestamps, incomplete rows, invalid values and an empty logbook
cause the entire import to fail without changing existing database records.
An unformatted numeric time such as `10.46` is read as `10:46`. Numeric times
with only one fractional digit are ambiguous and must be corrected to Excel
time format before import. Excel dates and times should normally be entered
and formatted as dates and times.

On the dedicated Windows PC:

1. Install the project's Python dependencies with
   `python -m pip install -r requirements.txt`.
2. Back up the database and apply
   `Database\migrations\022_ambient_logbook.sql` and then
   `Database\migrations\023_graphs_and_logbook_requests.sql` as a database
   owner or migration administrator. The application database user needs permission
   to create temporary tables; the migration grants `eln_app` access to the
   new table. Use the same `DB_HOST`, `DB_NAME`, `DB_USER` and `DB_PASSWORD`
   configuration as the application.
3. Ensure the Windows account running the web application can access the
   workbook at the path above. If the mapped drive differs for that account, set
   `LOGBOOK_XLSX_PATH` in the project `.env` to an accessible absolute path,
   preferably a UNC path. The application loads the project's `.env` via
   `database.py`; do not commit credentials. A mapped drive may be unavailable
   to an application running under a different Windows account.
4. If the previous automatic-import task was configured in Windows Task
   Scheduler, disable it and stop any previously running importer process.

The **Grafieken** navigation opens the temperature and humidity graphs. The
**Grafieken bekijken** permission controls viewing, and a separate import permission controls
the manual import button; the latter also requires graph-view permission.
Both permissions are initially assigned only to the built-in admin role and
can be assigned to other roles in Administration. The button starts an import
in the web application and reports percentage progress, completion or failure.
Keep the application running while an import is in progress; if it stops, retry
the import after restarting it. Check the application logs for import errors.
The graphs refresh after a successful import. Readings removed from Excel
remain in the database but are not shown in the graphs.

Curability results use the imported logbook, not the current Excel file: import
the latest readings before entering results. Each stage displays temperature
and humidity as arithmetic mean ± sample standard deviation, to one decimal
place, for readings from that stage's preparation time through its 24-hour or
7-day due time, inclusive. Repeated stages use their own preparation times.
The form shows the interval and reading count; at least two readings are
required per stage, but that count does not guarantee complete coverage.
Refresh the calculation if the logbook or preparation changes before saving.
Previously saved results are not recalculated.

Goal of v1.0: 
the Goal of V1 is to replace the excel-based lab records for quality control for a basic data management system to record and display the results.

*In scope V1.0*:
authentication and authorisation:
	- user login using user_id and password

User:
	- create and manage users (basic)
	- electronic signatures for tests

Samples:
	- Register samples
	- link samples to products

Test Results:
	- Register test results per sample
	- store measured values, units, timestamps and users.
	- multiple test results per sample supported

Display results: 
	- dislpay results per product group
	- Filter by batch_number and date
	- search batchnumber to get more detailed results

*out of scope (for V1)*	
	-audit trails and change history
	- regulatory complience
	- advanced reporting statistics
	- external system intergrations

*Assumptions and Simplifications
	- single lab environment
	- limited number of users
	- no regulatory validation needed
	- basic UI, focus on backend functionality

