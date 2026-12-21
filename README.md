# CPU Temp Control

Windows console prototype for everyday laptop use. Monitor first. No cloud, account, fan overrides, or voltage edits. Experimental, with no hardware validation yet. Keep the manufacturer's protections enabled. This cannot guarantee a temperature ceiling, prevent hardware failure or predict processor lifespan.

## First run

1. Install Python 3.11 or newer and run [LibreHardwareMonitor](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor/releases) with CPU monitoring enabled. It must expose CPU temperatures through WMI. Some devices or releases may lack this capability.
2. Open a terminal in this folder and run the following commands.

~~~powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
~~~

Compare the displayed temperature to the CPU package or die sensor under light and ordinary work. The display shows the highest recognized package or die reading, session sample mean and peak. Missing readings stop the session. A provider that keeps returning stale values cannot be detected reliably. Ctrl+C exits.

## Optional Windows experiment

Only after verifying the sensor, stop other power managers, select your normal Windows plan and record its name with powercfg /getactivescheme. Choose a target appropriate to your laptop. The example below uses 70 °C solely to demonstrate syntax.

~~~powershell
.\.venv\Scripts\python.exe app.py --target 70
~~~

When a reduction is first needed, the app creates a temporary duplicate with boost disabled on AC and battery using [powercfg](https://learn.microsoft.com/en-us/windows-hardware/design/device-experiences/powercfg-command-line-options). After 20 seconds at or above the target it requests the duplicate. After 60 seconds at least 5 °C below target it requests the original. Sampling is roughly every three seconds. Windows or firmware may restrict or ignore boost policies. This build has no additional cooling stage.

## Conflict management

Run without arguments to monitor alongside Camomile. Monitoring never edits plans, even when a previous session left a recovery record. Only one instance is allowed across Windows sessions. Close older versions before upgrading.

In automatic mode, a conflict displays **Monitoring only** and its reason in the console. Temperature sampling continues as long as the sensor is available. The app never terminates another utility. It will stay paused even after a utility closes. Exit the other controller, select your usual Windows plan and press **R** in the running console to recheck and restart the temperature timer. In a noninteractive terminal, restart with the same target instead.

| Check | Response |
|---|---|
| Recognized process at startup or while running | Pause even if the utility might be idle. |
| Recognized utility plan, leftover temporary plan or boost already off for both power sources | Decline automatic control at startup. |
| Another plan becomes active, including a manual switch back to the original | Stop switching and preserve that selection. |
| Original settings change | Pause and keep the edits. Release an unchanged temporary plan if owned. |
| Temporary settings or name change | Preserve the edited plan. If active, it can remain active until you change it. |
| Unavailable process scan or unverifiable plan settings | Pause automation. Inspect the message before retrying. |
| Missing temperature reading | Stop the session and attempt cleanup. |

The process check looks for Camomile.exe, CamomileService.exe, ThrottleStop.exe, XtuService.exe, RyzenMaster.exe and AMD Ryzen Master.exe. Names are case insensitive. This is a precaution, not a way to tell whether cooling is enabled. The app also checks the starting plan name and compares snapshots of both plans from Powercfg /qh on each control cycle. It requires readable AC and DC boost values. Unsupported output can prevent control.

Polling can miss short-lived changes between checks. Unknown utilities, renamed processes, direct hardware changes and firmware controls may be invisible. Do not deliberately run two active controllers. Alerts are console messages only.

## Recovery

Use Ctrl+C for normal exit. A hard exit may leave the reduced-boost plan active. After an interruption, review the active plan with powercfg /getactivescheme. Exit other controllers and run this explicit recovery command from the project folder.

~~~powershell
.\.venv\Scripts\python.exe app.py --restore
~~~

The recovery record at %LOCALAPPDATA%\CpuTempControl.recovery lists the original ID, temporary ID and a fingerprint of the configured temporary plan. Recovery switches back only if the temporary plan is still active and verified. Only an unchanged, inactive temporary plan can be deleted. A third plan remains selected.

If the record is incomplete, from the old two-line format, or the temporary plan changed, automatic cleanup may be refused. Select your preferred plan in Windows Power Options. Compare powercfg /list with the recorded IDs. Review any remaining temporary plan before deciding whether to keep it. If you keep it, rename it and move the recovery record to a backup location with the app closed. If the temporary plan is already gone, run --restore to clear the record.

## Windows validation checklist

1. With Camomile open, request automatic control. Confirm the console names the possible conflict, temperatures keep updating and Windows keeps its plan.
2. Exit Camomile, select the normal Windows plan, and press R. Confirm no plan is created until reduction is needed.
3. During a normal workload, manually switch to a different Windows plan. Confirm monitoring continues and the selection stays in place.
4. With the app closed, start a second test session and attempt another launch. Verify the second instance exits without affecting the running one.

Check actual plan changes with powercfg /getactivescheme, including on battery. Verify restoration on Ctrl+C and after closing the sensor provider. Compare identical everyday tasks at similar room temperature and power source. Record mean, peak, task duration and perceived lag. Stop if readings appear unreliable, temperatures stay unusually high or operation becomes unstable. Have persistent cooling problems inspected.

## Portability

thermal.py contains the shared policy. windows.py supplies the sensor and power adapters. app.py handles Windows session ownership and console output. New systems need validated native adapters and session handling. Start each port in monitoring mode. Never copy a device target automatically.

Run python -m unittest -v on any platform to exercise the policy and simulated Windows interactions. These tests do not exercise hardware.
