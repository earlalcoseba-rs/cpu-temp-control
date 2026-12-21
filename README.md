# CPU Temp Control

Windows desktop and console prototype for everyday laptop use. Monitor first. No cloud, account, fan overrides, or voltage edits. Experimental, with no hardware validation yet. Keep the manufacturer's protections enabled. This cannot guarantee a temperature ceiling, prevent hardware failure or predict processor lifespan.

## First run on your Windows laptop

1. Extract the Windows x64 download and run **CPU-Temp-Control.exe** on the physical laptop. No Python, LibreHardwareMonitor app, web server, sensor logs or folder setup is required. Close the previous version first.
2. Check the host name. You can keep Remote Desktop open while this app runs locally. Starting it inside the remote session would read the remote host. Automatic control and recovery are blocked there.
3. Leave Camomile running for the first test. The app starts in monitoring mode. Click **Check settings**. A Camomile conflict alongside current CPU readings is expected. Verify readings before turning off your existing controller.
4. If CPU readings are missing and the app detects a supported CPU family with no PawnIO registration, it offers the bundled **PawnIO 2.2.0** installer once per launch. Choose **No** to skip, or **Yes** to open the installer. Use the signed edition with default security settings. Windows may ask for administrator approval. On a managed machine, consult your administrator first.
5. Finish or cancel in the official setup window. The app checks for a live reading again and stays in monitoring mode. If you declined, **Install PawnIO** reopens the prompt when eligible. Click **Retry sensor** to check an externally installed driver. No automatic cooling is enabled by setup.

## Optional driver

The unmodified [official PawnIO installer](https://github.com/namazso/PawnIO.Setup/releases/tag/2.2.0) is packaged inside the app. The app does not silently install, upgrade, remove or reconfigure a driver. Installation is system-wide and persists after closing the app. A temperature reading is not guaranteed on every model. Access may require administrator permissions.

A working reading, registered driver or service, unsupported processor, unknown session, Remote Desktop, pending recovery or generic reader error suppresses automatic setup. If access is uncertain, the app skips setup. Check **Sensor help** and your administrator's policy. Do not disable Windows protections. The app never requests unrestricted mode.

Builds check the pinned SHA-256, Authenticode status and publisher. The packaged startup test validates the embedded installer without executing it. Immediately before launch the app checks the installer hash again and rechecks the local session and registration. Windows handles elevation of the installer only.

The single unsigned executable includes a private .NET Framework 4.8 CPU reader and LibreHardwareMonitorLib 0.9.6. The reader runs only while the app needs it, communicates through private standard streams, and closes with the app. Windows must have .NET Framework 4.8 or later. The optional PawnIO driver is a separate Windows component after installation. [Component notices and source](THIRD-PARTY.md).

## Desktop controls

- **Average** and **Peak** cover samples since opening the app. The chart shows up to five minutes. Gaps in readings break the line.
- **Enable cooling** runs fresh preflight checks even if a previous check passed. Set a target first. The initial 70 °C value is an example. Only request automatic mode after validating readings and exiting other controllers.
- **Stop cooling** releases the app's temporary plan and returns to monitoring. Use it before changing targets. A conflict suspends control. Resolve it, check again, then explicitly enable cooling to resume.
- **Restore** appears when recovery is pending. Review Windows Power Options before confirming recovery. See the recovery section below.
- Minimize to the taskbar or press Escape to keep monitoring. Close the window to exit and attempt cleanup. Leave it open while you work. There is no background service or startup task.

The chart and statistics stay in memory. Do not run the console and desktop versions at the same time.

## Build the desktop executable

On 64-bit Windows with Python 3.12 including Tk, the .NET SDK and the .NET Framework 4.8 targeting pack, run the following from the repository folder in PowerShell. Close any running instance first. The script downloads the pinned official installer at build time, uses an isolated build environment, runs the tests, packages the app and checks that the window initializes in the packaged executable without touching the power plan.

~~~powershell
.\build.ps1
~~~

The output is dist\CPU-Temp-Control.exe and its SHA-256 checksum.

## Optional console version

After building from source, run the following in PowerShell. The default console reader uses the same CPU helper. Use --log-dir only for the legacy CSV adapter if you already have LibreHardwareMonitor sensor logging enabled.

~~~powershell
.\.build-env\Scripts\python.exe app.py --check
.\.build-env\Scripts\python.exe app.py
~~~

The read-only check reports control eligibility and sensor availability separately. Exit code 1 indicates a blocked check. Monitoring without a target is read-only. Ctrl+C exits.

## Optional automatic control

Only after verifying live readings, exit other CPU power managers and select your usual plan. Keep Windows and manufacturer thermal protections enabled. Record your plan with powercfg /getactivescheme. The example target illustrates syntax, not a universal recommendation.

~~~powershell
.\.build-env\Scripts\python.exe app.py --target 70
~~~

When a reduction is first needed, the app creates a temporary duplicate with boost disabled on AC and battery using [powercfg](https://learn.microsoft.com/en-us/windows-hardware/design/device-experiences/powercfg-command-line-options). After 20 seconds at or above the target it requests the duplicate. After 60 seconds at least 5 °C below target it requests the original. Sampling is roughly every three seconds. Windows or firmware may restrict or ignore boost policies. This build has no additional cooling stage.

## Preflight and runtime checks

Automatic mode requires a verified local console, no outstanding recovery, no detected competing controller, readable power configuration, applicable boost settings, passing Windows group policy checks and a recent CPU sample. It checks for conflicts again during operation. Policy checks do not guarantee write access or a hardware response. Failed operations suspend automation.

| Console state | What to do |
|---|---|
| Active | The original plan or verified reduced-boost plan is selected. No action is needed. |
| Monitoring only | If blocked, resolve the reported issue, then press **R** to run checks again. **M** keeps monitoring until restart. Ctrl+C exits. No automatic retry of suspended control. |
| Unavailable | Check the CPU sensor and driver. Press **R** to retry the sensor. After readings recover press **R** again to recheck control. |

The app looks for known Camomile, ThrottleStop, Intel XTU and Ryzen Master processes, selected running services and plan names. A matching name can block an idle utility. Unknown tools and direct firmware changes may escape detection. No utility is terminated. After exiting another utility, check whether its power plan is still active.

The controller compares both power plans against their recorded settings and checks the selected plan on each cycle. It revalidates after a detected sleep, a polling gap over 8 seconds or an AC/battery change, resetting the temperature timer. Polling can miss changes between samples. The CPU reader requests an update for each sample and selects the highest valid CPU package or die temperature. Missing, invalid or timed-out responses (6 seconds) suspend control. The optional CSV adapter also rejects stale rows. A sensor producing frozen values with new timestamps cannot be identified reliably.

On suspension, the app attempts to release its own verified plan. An externally selected plan or edited temporary plan is preserved. A transition to a remote session blocks cleanup writes, so a reduced plan might remain active. Return to the laptop's local session for recovery. Status messages appear in the running window. One instance is allowed across Windows sessions.

## Recovery

Use Ctrl+C for normal exit. A hard exit may leave the reduced-boost plan active. After an interruption, review the active plan with powercfg /getactivescheme. Exit other controllers and run this explicit recovery command from the project folder.

~~~powershell
.\.build-env\Scripts\python.exe app.py --restore
~~~

The recovery record at %LOCALAPPDATA%\CpuTempControl.recovery lists the original ID, temporary ID and a fingerprint of the configured temporary plan. Recovery switches back only if the temporary plan is still active and verified. Only an unchanged, inactive temporary plan can be deleted. A third plan remains selected.

If the record is incomplete, from the old two-line format, or the temporary plan changed, automatic cleanup may be refused. Select your preferred plan in Windows Power Options. Compare powercfg /list with the recorded IDs. Review any remaining temporary plan before deciding whether to keep it. If you keep it, rename it and move the recovery record to a backup location with the app closed. If the temporary plan is already gone, run --restore to clear the record.

## Windows validation checklist

1. With Camomile open, run --check first. After confirming it is detected, request automatic control. Confirm the console names the possible conflict, temperatures keep updating and Windows keeps its plan.
2. Exit Camomile, select the normal Windows plan, and press R. Confirm no plan is created until reduction is needed.
3. During a normal workload, manually switch to a different Windows plan. Confirm monitoring continues and the selection stays in place.
4. With the app running, attempt another launch. Verify the second instance exits without affecting the running one.

Check actual plan changes with powercfg /getactivescheme, including on battery. Verify restoration on Ctrl+C and after loss of the CPU sensor. Test unplugging, reconnecting and waking the laptop. Check that control is blocked inside Remote Desktop with --check. Compare identical everyday tasks at similar room temperature and power source. Record mean, peak, task duration and perceived lag. Stop if readings appear unreliable, temperatures stay unusually high or operation becomes unstable. Have persistent cooling problems inspected.

## Portability

thermal.py contains the shared policy. direct.py manages the bundled reader in probe/. sensors.py supports legacy local logs. windows.py and system_checks.py handle Windows power management and preflight checks. app.py handles Windows session ownership and console output. New systems need validated native adapters and session handling. Start each port in monitoring mode. Never copy a device target automatically.

Run python -m unittest -v on any platform to exercise the policy and simulated Windows interactions. These tests do not exercise hardware.
