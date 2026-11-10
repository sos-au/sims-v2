Steps to install the package:

1. Unzip the package folder and go to the backend folder. Update the sims-config.env file to add the DNS resolver,
for example, PUBLIC_APP_ORIGIN=http://sims-mel.sosau.org. This URL will then be hardcoded in the ID card QR code.

2. Start the application:
WINDOWS: double-click 'start-sims.cmd'.
MacOS: double-click 'start-sims.command'.
This opens a black window (console window) that starts the backend services. After a few minutes it will vanish
and the SIMS application will open in a new browser tab.

3. On start-up, sims-config.env will be copied to the app's working folder:
WINDOWS: C:\Users\USERNAME\AppData\Local\SIMS (AppData is hidden by default, so unhide it)
MacOS: Open Finder, click Go in the menu bar, hold the Option key, Library will appear in the menu, click Library,
then go to Library/Application Support/SIMS

The above location stores the SQLite database file and the media folder.

4. Stop the application:
WINDOWS: double-click 'stop-sims.cmd'.
MacOS: double-click 'stop-sims.command'.
This gracefully shuts down the app. Always use it to stop SIMS, to avoid any data loss.

sims-config.env working details:
First time on the server: turn on the three lines in backend/sims-config.env and set your server address. Start saves a copy into the data folder.
Every new package after that: do nothing. The new package's file is all comments, so start leaves your saved copy alone and keeps your values.
Changing a value later: set every setting you use in the new package's file, because start then replaces the whole saved copy with that file.
