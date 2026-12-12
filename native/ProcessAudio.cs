using System;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;

[ComImport, Guid("72A22D78-CDE4-431D-B8CC-843A71199B6D"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IActivateOperation
{
    [PreserveSig] int GetActivateResult(out int result, [MarshalAs(UnmanagedType.IUnknown)] out object audioClient);
}

[ComVisible(true), Guid("41D949AB-9862-444A-80F6-C261334DA5EB"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IActivateHandler
{
    [PreserveSig] int ActivateCompleted(IActivateOperation operation);
}

[ComVisible(true), Guid("94EA2B94-E9CC-49E0-C0FF-EE64CA8F5B90"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IAgileObject { }

[ComVisible(true), ClassInterface(ClassInterfaceType.None)]
public sealed class ActivateHandler : IActivateHandler, IAgileObject
{
    public readonly ManualResetEvent Completed = new ManualResetEvent(false);
    public object Client;
    public int Result;

    public int ActivateCompleted(IActivateOperation operation)
    {
        int result;
        int call = operation.GetActivateResult(out result, out Client);
        Result = call < 0 ? call : result;
        Completed.Set();
        return 0;
    }
}

[StructLayout(LayoutKind.Sequential, Pack = 2)]
public struct WaveFormat
{
    public ushort Tag, Channels;
    public uint SampleRate, BytesPerSecond;
    public ushort BlockAlign, BitsPerSample, Extra;
}

[StructLayout(LayoutKind.Sequential)]
public struct BlobVariant
{
    public ushort Type, Reserved1, Reserved2, Reserved3;
    public uint Size;
    public IntPtr Data;
}

[ComImport, Guid("1CB9AD4C-DBFA-4C32-B178-C2F568A703B2"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IAudioClient
{
    [PreserveSig] int Initialize(int shareMode, uint flags, long buffer, long periodicity, ref WaveFormat format, IntPtr session);
    [PreserveSig] int GetBufferSize(out uint frames);
    [PreserveSig] int GetStreamLatency(out long latency);
    [PreserveSig] int GetCurrentPadding(out uint frames);
    [PreserveSig] int IsFormatSupported(int shareMode, IntPtr format, IntPtr closest);
    [PreserveSig] int GetMixFormat(out IntPtr format);
    [PreserveSig] int GetDevicePeriod(out long defaultPeriod, out long minimumPeriod);
    [PreserveSig] int Start();
    [PreserveSig] int Stop();
    [PreserveSig] int Reset();
    [PreserveSig] int SetEventHandle(IntPtr handle);
    [PreserveSig] int GetService(ref Guid iid, [MarshalAs(UnmanagedType.IUnknown)] out object service);
}

[ComImport, Guid("C8ADBD64-E71E-48A0-A4DE-185C395CD317"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IAudioCaptureClient
{
    [PreserveSig] int GetBuffer(out IntPtr data, out uint frames, out uint flags, IntPtr devicePosition, IntPtr clockPosition);
    [PreserveSig] int ReleaseBuffer(uint frames);
    [PreserveSig] int GetNextPacketSize(out uint frames);
}

internal static class ProcessAudio
{
    [DllImport("Mmdevapi.dll", CharSet = CharSet.Unicode, ExactSpelling = true)]
    private static extern int ActivateAudioInterfaceAsync(
        string device, ref Guid iid, ref BlobVariant parameters, IActivateHandler handler, out IActivateOperation operation);

    private static void Check(int result)
    {
        if (result < 0) Marshal.ThrowExceptionForHR(result);
    }

    [MTAThread]
    private static int Main(string[] args)
    {
        try
        {
            int pid, seconds;
            if (args.Length != 3 || !int.TryParse(args[0], out pid) || pid <= 0 ||
                !int.TryParse(args[1], out seconds) || seconds < 8 || seconds > 20) return 2;
            if (!String.Equals(Process.GetProcessById(pid).ProcessName, "cloudmusic", StringComparison.OrdinalIgnoreCase)) return 2;
            Capture(pid, seconds, args[2]);
            return 0;
        }
        catch (Exception error)
        {
            Console.Error.WriteLine(error.Message);
            return 1;
        }
    }

    private static void Capture(int pid, int seconds, string filename)
    {
        var handler = new ActivateHandler();
        IntPtr settings = Marshal.AllocHGlobal(12);
        IActivateOperation operation = null;
        try
        {
            // AUDIOCLIENT_ACTIVATION_TYPE_PROCESS_LOOPBACK, process ID, INCLUDE_TARGET_PROCESS_TREE.
            Marshal.WriteInt32(settings, 0, 1);
            Marshal.WriteInt32(settings, 4, pid);
            Marshal.WriteInt32(settings, 8, 0);
            var parameters = new BlobVariant { Type = 65, Size = 12, Data = settings }; // VT_BLOB
            var audioId = typeof(IAudioClient).GUID;
            Check(ActivateAudioInterfaceAsync("VAD\\Process_Loopback", ref audioId, ref parameters, handler, out operation));
            if (!handler.Completed.WaitOne(4000)) throw new TimeoutException("Audio client activation timed out");
            Check(handler.Result);
        }
        finally
        {
            if (operation != null) Marshal.ReleaseComObject(operation);
            Marshal.FreeHGlobal(settings);
        }

        var client = (IAudioClient)handler.Client;
        var format = new WaveFormat { Tag = 1, Channels = 2, SampleRate = 44100, BytesPerSecond = 176400, BlockAlign = 4, BitsPerSample = 16 };
        const uint loopback = 0x00020000, eventCallback = 0x00040000, autoConvert = 0x80000000;
        Check(client.Initialize(0, loopback | eventCallback | autoConvert, 0, 0, ref format, IntPtr.Zero));
        var captureId = typeof(IAudioCaptureClient).GUID;
        object service;
        Check(client.GetService(ref captureId, out service));
        var capture = (IAudioCaptureClient)service;
        using (var available = new AutoResetEvent(false))
        using (var writer = new BinaryWriter(new FileStream(filename, FileMode.CreateNew)))
        {
            Check(client.SetEventHandle(available.SafeWaitHandle.DangerousGetHandle()));
            writer.Write(new byte[44]);
            Check(client.Start());
            var elapsed = Stopwatch.StartNew();
            int bytes = 0;
            var buffer = new byte[8192];
            try
            {
                while (elapsed.Elapsed.TotalSeconds < seconds)
                {
                    available.WaitOne(100);
                    uint pending;
                    Check(capture.GetNextPacketSize(out pending));
                    while (pending != 0)
                    {
                        IntPtr data;
                        uint frames, flags;
                        Check(capture.GetBuffer(out data, out frames, out flags, IntPtr.Zero, IntPtr.Zero));
                        try
                        {
                            int length = checked((int)frames * format.BlockAlign);
                            if (length > buffer.Length) buffer = new byte[length];
                            if ((flags & 2) != 0 || data == IntPtr.Zero) Array.Clear(buffer, 0, length);
                            else Marshal.Copy(data, buffer, 0, length);
                            writer.Write(buffer, 0, length);
                            bytes += length;
                        }
                        finally { Check(capture.ReleaseBuffer(frames)); }
                        Check(capture.GetNextPacketSize(out pending));
                    }
                }
            }
            finally { client.Stop(); }

            writer.Seek(0, SeekOrigin.Begin);
            writer.Write(Encoding.ASCII.GetBytes("RIFF"));
            writer.Write(36 + bytes);
            writer.Write(Encoding.ASCII.GetBytes("WAVEfmt "));
            writer.Write(16);
            writer.Write(format.Tag);
            writer.Write(format.Channels);
            writer.Write(format.SampleRate);
            writer.Write(format.BytesPerSecond);
            writer.Write(format.BlockAlign);
            writer.Write(format.BitsPerSample);
            writer.Write(Encoding.ASCII.GetBytes("data"));
            writer.Write(bytes);
        }
    }
}
