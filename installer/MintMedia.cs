using System;
using System.IO;
using System.Net.Http;
using System.Runtime.InteropServices;
using Microsoft.Win32.SafeHandles;
using System.Linq;
using System.Security.Cryptography;
using System.Threading;
using System.Threading.Tasks;

static class MintMedia
{
    public static async Task Export(string sourcePath, string path, CancellationToken stop, IProgress<int> progress) {
        string root = Path.GetPathRoot(Path.GetFullPath(path));
        var volume = new DriveInfo(root);
        if ((volume.DriveType != DriveType.Fixed && volume.DriveType != DriveType.Removable) ||
            volume.DriveFormat != "NTFS")
            throw new InvalidDataException("Select a personal NTFS backup drive.");
        using (var source = OpenImage(sourcePath)) {
            if (source.Length > volume.AvailableFreeSpace - LinuxUsage.GiB)
                throw new InvalidDataException("Allow space for the entire logical image plus 1 GiB on the backup drive.");
            await CopyImage(source, path, stop, progress).ConfigureAwait(false);
        }
    }

    public static FileStream OpenImage(string sourcePath) {
        var parent = Path.GetDirectoryName(sourcePath);
        if (Path.GetFileName(sourcePath) != "mint.ext4" ||
            (File.GetAttributes(parent) & FileAttributes.ReparsePoint) != 0 ||
            (File.GetAttributes(sourcePath) & (FileAttributes.ReparsePoint | FileAttributes.Directory)) != 0)
            throw new InvalidDataException("Unsupported image path.");
        if (Directory.EnumerateFileSystemEntries(parent, "active09").Any())
            throw new InvalidDataException("Unclosed session. Leave the marker in place.");
        return new FileStream(sourcePath, FileMode.Open, FileAccess.Read, FileShare.Read, 1024*1024, true);
    }

    internal static async Task CopyImage(FileStream source, string path, CancellationToken stop, IProgress<int> progress,
                                         bool sparseRestore=false) {
        LinuxUsage.Image(source);
        source.Position = 0;
        using (var hash = SHA256.Create())
        using (var reader = new CryptoStream(source, hash, CryptoStreamMode.Read)) {
            await Receive(reader, path, source.Length, null, stop, progress, hash, sparseRestore).ConfigureAwait(false);
        }
    }

    // Linux Mint's signed 22.3 checksum list. See installer/README.md.
    public const string Name = "linuxmint-22.3-cinnamon-64bit.iso";
    public const string Digest = "a081ab202cfda17f6924128dbd2de8b63518ac0531bcfe3f1a1b88097c459bd4";
    public const long Bytes = 3091660800;
    const string Mirror = "https://mirrors.edge.kernel.org/linuxmint/stable/22.3/";

    public static void Verify(Stream file, long length, string expected, CancellationToken stop, IProgress<int> progress, bool image = false)
    {
        if (file.Length != length || file.Position != 0)
            throw new InvalidDataException(image ? "Image size changed during export." : "Unexpected file size. Choose the Mint 22.3 Cinnamon 64-bit ISO.");
        byte[] buffer = new byte[1024 * 1024];
        using (var hash = SHA256.Create()) {
            int prior = -1;
            while (file.Position < length) {
                stop.ThrowIfCancellationRequested();
                int count = file.Read(buffer, 0, buffer.Length);
                if (count == 0) throw new EndOfStreamException();
                hash.TransformBlock(buffer, 0, count, buffer, 0);
                int percent = (int)(100 * file.Position / length);
                if (prior != percent) progress.Report(prior = percent);
            }
            hash.TransformFinalBlock(buffer, 0, 0);
            if (file.Position != length || BitConverter.ToString(hash.Hash).Replace("-", "").ToLowerInvariant() != expected)
                throw new InvalidDataException("Checksum mismatch. Do not use this file.");
        }
    }

    public static void Check(string path, CancellationToken stop, IProgress<int> progress)
    {
        using (var file = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read))
            Verify(file, Bytes, Digest, stop, progress);
    }

    [DllImport("kernel32.dll",SetLastError=true)]
    static extern bool DeviceIoControl(SafeFileHandle handle,uint code,IntPtr input,int inputSize,
        IntPtr output,int outputSize,out uint returned,IntPtr overlap);
    static bool Empty(byte[] data,int start,int count) {
        for (int i=start;i<start+count;i++) if (data[i]!=0) return false;
        return true;
    }
    // Publish the final name only after rereading the flushed file and checking its digest.
    internal static async Task Receive(Stream source, string path, long length, string digest,
                                       CancellationToken stop, IProgress<int> progress, SHA256 sourceHash = null,
                                       bool sparseRestore=false)
    {
        if (File.Exists(path) || Directory.Exists(path)) throw new IOException("Choose a new filename.");
        string partial = path + "." + Guid.NewGuid().ToString("N") + ".partial";
        bool created = false;
        try {
            using (var file = new FileStream(partial, FileMode.CreateNew, FileAccess.ReadWrite, FileShare.None, 65536, !sparseRestore)) {
                created = true;
                var volume = sparseRestore ? new DriveInfo(Path.GetPathRoot(path)) : null;
                if (sparseRestore && Environment.OSVersion.Platform==PlatformID.Win32NT) {
                    uint returned;
                    if (!DeviceIoControl(file.SafeFileHandle,0x900c4,IntPtr.Zero,0,IntPtr.Zero,0,out returned,IntPtr.Zero))
                        throw new IOException("Cannot create a sparse NTFS image.");
                }
                byte[] buf = new byte[256 * 1024];
                int prior = -1;
                long written=0;
                while (true) {
                    stop.ThrowIfCancellationRequested();
                    int n = await source.ReadAsync(buf, 0, buf.Length, stop).ConfigureAwait(false);
                    if (n == 0) break;
                    if (file.Position > length - n) throw new InvalidDataException("Oversized download.");
                    if (!sparseRestore) await file.WriteAsync(buf, 0, n, stop).ConfigureAwait(false);
                    else {
                        // Imported images may be much larger than free space on C:.
                        for (int off=0; off<n; off+=65536) {
                            int size=Math.Min(65536,n-off);
                            if (Empty(buf,off,size)) file.Seek(size,SeekOrigin.Current);
                            else {
                                if (written==0 && volume.AvailableFreeSpace < 43*LinuxUsage.GiB)
                                    throw new IOException("Restoring this image would consume the Windows reserve.");
                                file.Write(buf,off,size);
                                written+=size; if (written>=64*1024*1024) written=0;
                            }
                        }
                    }
                    int percent = (int)(100 * file.Position / length);
                    if (prior != percent) progress.Report(prior = percent);
                }
                if (sparseRestore && file.Position==length) file.SetLength(length);
                file.Flush(true);
                file.Position = 0;
                progress.Report(-1);
                if (sourceHash != null)
                    digest = BitConverter.ToString(sourceHash.Hash).Replace("-", "").ToLowerInvariant();
                Verify(file, length, digest, stop, progress, sourceHash != null);
            }
            stop.ThrowIfCancellationRequested();
            File.Move(partial, path);
            created = false;
        } finally {
            if (created) File.Delete(partial);
        }
    }

    public static async Task Download(string path, CancellationToken stop, IProgress<int> progress)
    {
        using (var client = new HttpClient(new HttpClientHandler { AllowAutoRedirect = false }))
        using (var response = await client.GetAsync(Mirror + Name, HttpCompletionOption.ResponseHeadersRead, stop).ConfigureAwait(false)) {
            response.EnsureSuccessStatusCode();
            var length = response.Content.Headers.ContentLength;
            if (length.HasValue && length != Bytes) throw new InvalidDataException("Unexpected download size.");
            using (var input = await response.Content.ReadAsStreamAsync().ConfigureAwait(false))
            using (stop.Register(() => input.Dispose()))
                await Receive(input, path, Bytes, Digest, stop, progress).ConfigureAwait(false);
        }
    }
}
