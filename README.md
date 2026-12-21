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

The app creates a temporary duplicate with boost disabled on AC and battery using [powercfg](https://learn.microsoft.com/en-us/windows-hardware/design/device-experiences/powercfg-command-line-options). After 20 seconds at or above the target it requests the duplicate. After 60 seconds at least 5 °C below target it requests the original. Sampling is roughly every three seconds. Windows or firmware may restrict or ignore boost policies. This build has no additional cooling stage.

Press Ctrl+C to restore. A manual switch to a third plan stops automation and preserves that selection. A hard exit can leave the duplicate active. Restart the app for recovery or run the command below. If recovery fails, manually select the recorded original in Windows Power Options. Check for leftover duplicate plans after setup errors. Recovery state lives in %LOCALAPPDATA%\CpuTempControl.recovery.

~~~powershell
.\.venv\Scripts\python.exe app.py --restore
~~~

Check actual plan changes with powercfg /getactivescheme, including on battery. Verify restoration on Ctrl+C and after closing the sensor provider. Compare identical everyday tasks at similar room temperature and power source. Record mean, peak, task duration and perceived lag. Stop if readings appear unreliable, temperatures stay unusually high or operation becomes unstable. Have persistent cooling problems inspected.

## Portability

thermal.py contains the shared policy. windows.py supplies the sensor and power adapters. app.py handles Windows session ownership and console output. New systems need validated native adapters and session handling. Start each port in monitoring mode. Never copy a device target automatically.

Run python -m unittest -v on any platform to exercise the policy and simulated Windows interactions. These tests do not exercise hardware.
