using System;
using System.Globalization;
using System.Security.Principal;
using LibreHardwareMonitor.Hardware;
using Driver = LibreHardwareMonitor.PawnIo.PawnIo;

// One private pipe per app. Only CPU sensors are opened. No power or fan writes.
internal static class Program
{
    private static bool Package(string name)
    {
        switch (name.ToLowerInvariant())
        {
            case "cpu package":
            case "core (tctl/tdie)":
            case "cpu (tctl/tdie)":
            case "core (tdie)":
                return true;
            default:
                return false;
        }
    }

    private static string Sample(Computer computer)
    {
        float hottest = 0;
        foreach (IHardware cpu in computer.Hardware)
        {
            if (cpu.HardwareType != HardwareType.Cpu) continue;
            string id = cpu.Identifier.ToString().ToLowerInvariant();
            if (!id.StartsWith("/intelcpu/") && !id.StartsWith("/amdcpu/"))
                return "UNSUPPORTED";
            cpu.Update();
            bool found = false;
            foreach (ISensor sensor in cpu.Sensors)
            {
                if (sensor.SensorType != SensorType.Temperature || !Package(sensor.Name)) continue;
                if (!sensor.Value.HasValue) return "UNAVAILABLE";
                float value = sensor.Value.Value;
                if (!(value > 0 && value <= 125)) return "INVALID";
                found = true;
                hottest = Math.Max(hottest, value);
            }
            if (!found) return "UNAVAILABLE";
        }
        return hottest > 0 ? hottest.ToString("R", CultureInfo.InvariantCulture) : "UNSUPPORTED";
    }

    private static string Missing()
    {
        if (!Driver.IsInstalled) return "DRIVER";
        using (WindowsIdentity identity = WindowsIdentity.GetCurrent())
        {
            return new WindowsPrincipal(identity).IsInRole(WindowsBuiltInRole.Administrator)
                ? "UNAVAILABLE" : "ACCESS";
        }
    }

    public static int Main()
    {
        Computer computer = null;
        try
        {
            string request;
            while ((request = Console.ReadLine()) != null)
            {
                if (request == "probe")
                {
                    // Load the real assembly in the packaged smoke test without opening hardware.
                    var check = new Computer { IsCpuEnabled = true };
                    Console.WriteLine(check.IsCpuEnabled && Package("CPU Package") ? "READY" : "ERROR");
                    continue;
                }
                if (request != "read") return 1;
                try
                {
                    if (computer == null)
                    {
                        computer = new Computer { IsCpuEnabled = true };
                        computer.Open();
                    }
                    string result = Sample(computer);
                    Console.WriteLine(result == "UNAVAILABLE" ? Missing() : result);
                }
                catch (Exception)
                {
                    Console.WriteLine("ERROR");
                    return 2;
                }
            }
            return 0;
        }
        finally
        {
            if (computer != null) computer.Close();
        }
    }
}
