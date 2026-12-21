# CPU Temp Control

Windows desktop and console prototype for everyday laptop use. Monitor first. No cloud, account, fan overrides, or voltage edits. Experimental, with no hardware validation yet. Keep the manufacturer's protections enabled. This cannot guarantee a temperature ceiling, prevent hardware failure or predict processor lifespan.

## First run on your Windows laptop

Minimize Remote Desktop. Run LibreHardwareMonitor and this app on the **physical laptop** in a local Windows session. Compare the printed host name with the laptop's device name. You can then return to remote work and leave both running locally. Starting the app inside Remote Desktop monitors that host if it provides a supported local log. Remote or unverified sessions cannot activate or restore plans.

1. Extract [LibreHardwareMonitor 0.9.6](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor/releases/tag/v0.9.6) into a writable folder on a local fixed drive. Avoid synced folders and network shares.
2. In LibreHardwareMonitor, confirm you see a CPU package or die temperature. Select **Options → Logging Interval → 2 seconds**, then enable **Options → Log Sensors**. Keep it running. Wait for a LibreHardwareMonitorLog-*.csv file beside the executable.
3. Open **CPU-Temp-Control.exe** on your laptop. Select **Choose folder** and point to the LibreHardwareMonitor folder. Leave Camomile running for the first test. The app starts in monitoring mode every time.
4. Click **Check settings** for a read-only check. With Camomile active, a conflict message alongside current CPU readings is expected. Monitor for a few minutes and compare to the same package or die temperature in LibreHardwareMonitor.

## Desktop controls

The executable bundles Python, Tk and Windows dependencies. LibreHardwareMonitor runs separately. No Python installation, shell commands, extra web server or account are required to use the built app. The executable is unsigned.

- **Average** and **Peak** cover samples since opening the app or changing sensor folders. The chart shows up to five minutes. Gaps in readings break the line.
- **Enable cooling** runs fresh preflight checks even if a previous check passed. Set a target first. The initial 70 °C value is an example. Only request automatic mode after validating readings and exiting other controllers.
- **Stop cooling** releases the app's temporary plan and returns to monitoring. Use it before changing folders or targets. A conflict suspends control. Resolve it, check again, then explicitly enable cooling to resume.
- **Restore** appears when recovery is pending. Review Windows Power Options before confirming recovery. See the recovery section below.
- Minimize to the taskbar or press Escape to keep monitoring. Close the window to exit and attempt cleanup. Leave it open while you work. There is no background service or startup task.

Only the sensor directory is saved as a preference, in %LOCALAPPDATA%\CpuTempControl\folder.txt. The chart and statistics stay in memory. Do not run the console and desktop versions at the same time.

## Build the desktop executable

On 64-bit Windows with Python 3.12 including Tk, run the following from the repository folder in PowerShell. Close any running instance first. The script uses an isolated build environment, runs the tests, packages the app and checks that the window initializes in the packaged executable without touching the power plan.

~~~powershell
.\build.ps1
~~~

The output is dist\CPU-Temp-Control.exe and its SHA-256 checksum.

## Optional console version

Install Python 3.11 or later. Open PowerShell in the CPU Temp Control folder. Adjust the example path below to the actual LibreHardwareMonitor folder.

~~~powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$logs = 'C:\Apps\LibreHardwareMonitor'
.\.venv\Scripts\python.exe app.py --log-dir $logs --check
.\.venv\Scripts\python.exe app.py --log-dir $logs
~~~

**Leave Camomile on for this first test.** The read-only check reports control eligibility and sensor availability separately. A control block for Camomile with a passing sensor is the expected result. Exit code 1 indicates a blocked check. Monitoring without a target is read-only regardless of that result. Ctrl+C exits. Neither command applies or restores a power plan.

The console shows the timestamp, highest recognized CPU package or die reading, mean and peak of sampled readings. Compare with the same sensor in LibreHardwareMonitor. The CSV reader supports standard Intel CPU Package and AMD Core (Tdie) or Core (Tctl/Tdie) labels. Default log directory is the current working directory. No web server or LibreHardwareMonitor WMI provider is needed. The app still uses Windows WMI to query running utilities and services.

Logs contain hardware history and can accumulate. Disable logging when finished with the app and manage old files locally. Do not commit logs.

## Optional automatic control

Only after verifying live readings, exit other CPU power managers and select your usual plan. Keep Windows and manufacturer thermal protections enabled. Record your plan with powercfg /getactivescheme. The example target illustrates syntax, not a universal recommendation.

~~~powershell
.\.venv\Scripts\python.exe app.py --log-dir $logs --target 70
~~~

When a reduction is first needed, the app creates a temporary duplicate with boost disabled on AC and battery using [powercfg](https://learn.microsoft.com/en-us/windows-hardware/design/device-experiences/powercfg-command-line-options). After 20 seconds at or above the target it requests the duplicate. After 60 seconds at least 5 °C below target it requests the original. Sampling is roughly every three seconds. Windows or firmware may restrict or ignore boost policies. This build has no additional cooling stage.

## Preflight and runtime checks

Automatic mode requires a verified local console, no outstanding recovery, no detected competing controller, readable power configuration, applicable boost settings, passing Windows group policy checks and a recent CPU sample. It checks for conflicts again during operation. Policy checks do not guarantee write access or a hardware response. Failed operations suspend automation.

| Console state | What to do |
|---|---|
| Active | The original plan or verified reduced-boost plan is selected. No action is needed. |
| Monitoring only | If blocked, resolve the reported issue, then press **R** to run checks again. **M** keeps monitoring until restart. Ctrl+C exits. No automatic retry of suspended control. |
| Unavailable | Verify the folder, logging interval and CPU readings. Monitoring returns with valid data. Press **R** to recheck before resuming control. |

The app looks for known Camomile, ThrottleStop, Intel XTU and Ryzen Master processes, selected running services and plan names. A matching name can block an idle utility. Unknown tools and direct firmware changes may escape detection. No utility is terminated. After exiting another utility, check whether its power plan is still active.

The controller compares both power plans against their recorded settings and checks the selected plan on each cycle. It revalidates after a detected sleep, a polling gap over 8 seconds or an AC/battery change, resetting the temperature timer. Polling can miss changes between samples. Duplicate log timestamps do not count as new samples. Missing, invalid, future-dated or stale readings (over 8 seconds old) suspend control. A sensor producing frozen values with new timestamps cannot be identified reliably.

On suspension, the app attempts to release its own verified plan. An externally selected plan or edited temporary plan is preserved. A transition to a remote session blocks cleanup writes, so a reduced plan might remain active. Return to the laptop's local session for recovery. Status messages appear in the running window. One instance is allowed across Windows sessions.

## Recovery

Use Ctrl+C for normal exit. A hard exit may leave the reduced-boost plan active. After an interruption, review the active plan with powercfg /getactivescheme. Exit other controllers and run this explicit recovery command from the project folder.

~~~powershell
.\.venv\Scripts\python.exe app.py --restore
~~~

The recovery record at %LOCALAPPDATA%\CpuTempControl.recovery lists the original ID, temporary ID and a fingerprint of the configured temporary plan. Recovery switches back only if the temporary plan is still active and verified. Only an unchanged, inactive temporary plan can be deleted. A third plan remains selected.

If the record is incomplete, from the old two-line format, or the temporary plan changed, automatic cleanup may be refused. Select your preferred plan in Windows Power Options. Compare powercfg /list with the recorded IDs. Review any remaining temporary plan before deciding whether to keep it. If you keep it, rename it and move the recovery record to a backup location with the app closed. If the temporary plan is already gone, run --restore to clear the record.

## Windows validation checklist

1. With Camomile open, run --check first. After confirming it is detected, request automatic control. Confirm the console names the possible conflict, temperatures keep updating and Windows keeps its plan.
2. Exit Camomile, select the normal Windows plan, and press R. Confirm no plan is created until reduction is needed.
3. During a normal workload, manually switch to a different Windows plan. Confirm monitoring continues and the selection stays in place.
4. With the app running, attempt another launch. Verify the second instance exits without affecting the running one.

Check actual plan changes with powercfg /getactivescheme, including on battery. Verify restoration on Ctrl+C and after stopping logging for over 8 seconds. Test unplugging, reconnecting and waking the laptop. Check that control is blocked inside Remote Desktop with --check. Compare identical everyday tasks at similar room temperature and power source. Record mean, peak, task duration and perceived lag. Stop if readings appear unreliable, temperatures stay unusually high or operation becomes unstable. Have persistent cooling problems inspected.

## Portability

thermal.py contains the shared policy. sensors.py reads local logs. windows.py and system_checks.py handle Windows power management and preflight checks. app.py handles Windows session ownership and console output. New systems need validated native adapters and session handling. Start each port in monitoring mode. Never copy a device target automatically.

Run python -m unittest -v on any platform to exercise the policy and simulated Windows interactions. These tests do not exercise hardware.
