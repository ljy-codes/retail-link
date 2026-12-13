using Microsoft.Win32;
using System.Security.AccessControl;
using System.Security.Principal;
using System.Text.Json;

namespace RetailLink.Setup;
internal static class InstallerFaultChecks
{
 const string Registration = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\RetailLink";
 private static readonly List<object> Checks = new();
 private static void Check(bool pass, string name) { Checks.Add(new { name, pass }); Console.WriteLine($"{(pass ? "PASS" : "FAIL")} {name}"); if (!pass) throw new InvalidOperationException(name); }
 private static void Reject(Action action, string name) { try { action(); } catch { Check(true, name); return; } Check(false, name); }
 private sealed class StageAction(Action action) : IProgress<string> { public void Report(string message) { if (message.Contains("创建快捷方式")) action(); } }
 private static Options Options(string path, bool registry = false) => new() { InstallDirectory = path, NoRegistry = !registry, CreateStartMenuShortcut = false, CreateDesktopShortcut = false, LaunchAfterInstall = false };
 [System.Runtime.InteropServices.DllImport("advapi32.dll")]
 private static extern int RegSetKeySecurity(IntPtr key, uint information, byte[] descriptor);
 private static void RequireOwnedRegistryFixture()
 {
  using var key = Registry.CurrentUser.OpenSubKey(Registration);
  if(key is null || key.ValueCount != 1 || key.GetValueNames()[0] != "fixture" ||
     key.GetValueKind("fixture") != RegistryValueKind.String || (string?)key.GetValue("fixture") != "keep" ||
     key.SubKeyCount != 1 || key.GetSubKeyNames()[0] != "fixture-child")
   throw new InvalidOperationException("Registry fixture signature changed; registration preserved");
  using var child = key.OpenSubKey("fixture-child");
  if(child is null || child.ValueCount != 1 || child.GetValueNames()[0] != "sentinel" ||
     child.GetValueKind("sentinel") != RegistryValueKind.String || (string?)child.GetValue("sentinel") != "keep-child" || child.SubKeyCount != 0)
   throw new InvalidOperationException("Registry child fixture signature changed; registration preserved");
 }
 private static void PersistFixtureDacl(RegistrySecurity acl)
 {
  RequireOwnedRegistryFixture();
  using var key = Registry.CurrentUser.OpenSubKey(Registration, RegistryKeyPermissionCheck.Default,
   RegistryRights.ReadPermissions | RegistryRights.ChangePermissions)
   ?? throw new InvalidOperationException("Cannot open registry fixture ACL");
  // Default avoids demanding denied write rights. Its managed key is read-only, so persist
  // only the DACL through the already-authorized native handle, preserving owner/group/SACL.
  var error = RegSetKeySecurity(key.Handle.DangerousGetHandle(), 4, acl.GetSecurityDescriptorBinaryForm());
  if(error != 0) throw new System.ComponentModel.Win32Exception(error, "Cannot restore registry fixture DACL");
 }
 [STAThread]
 static int Main(string[] args)
 {
  var output = args.Length > 0 ? args[0] : Path.Combine(Path.GetTempPath(), "RetailLink-Fault-Evidence");
  Directory.CreateDirectory(output);
  var root = Path.Combine(Path.GetTempPath(), "RetailLink-Fault-" + Guid.NewGuid().ToString("N"));
  var target = Path.Combine(root, "零售通");
  Directory.CreateDirectory(root);
  var identity = WindowsIdentity.GetCurrent().User!;
  RegistrySecurity? registryAcl = null;
  bool createdRegistry = false;
  bool checksCompleted = false;
  var errors = new List<string>();
  try
  {
   using(var existing = Registry.CurrentUser.OpenSubKey(Registration)) Check(existing is null, "No pre-existing actual product registration");
   if(args.Contains("--registry-only") || args.Contains("--registry-acl-only"))
   {
    using(var key = Registry.CurrentUser.CreateSubKey(Registration, true))
    { createdRegistry = true; key.SetValue("fixture", "keep"); registryAcl = key.GetAccessControl(); using var child = key.CreateSubKey("fixture-child"); child.SetValue("sentinel", "keep-child"); }
    var capture = typeof(Program).GetMethod("CaptureRegistration", System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Static)!;
    var restore = typeof(Program).GetMethod("RestoreRegistration", System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Static)!;
    var snapshot = capture.Invoke(null, null);
    restore.Invoke(null, new[] { snapshot });
    using var keyAfter = Registry.CurrentUser.OpenSubKey(Registration);
    using var childAfter = keyAfter?.OpenSubKey("fixture-child");
    Check((string?)childAfter?.GetValue("sentinel") == "keep-child", "Registry restore preserves original subtree even when no writes occurred");
    if(args.Contains("--registry-acl-only"))
    {
     var deniedAcl = new RegistrySecurity(); deniedAcl.SetSecurityDescriptorSddlForm(registryAcl!.GetSecurityDescriptorSddlForm(AccessControlSections.All));
     deniedAcl.AddAccessRule(new RegistryAccessRule(identity, RegistryRights.SetValue | RegistryRights.CreateSubKey | RegistryRights.Delete, AccessControlType.Deny));
     PersistFixtureDacl(deniedAcl);
     using(var deniedKey = Registry.CurrentUser.OpenSubKey(Registration))
      Check(deniedKey!.GetAccessControl().GetAccessRules(true,false,typeof(SecurityIdentifier)).Cast<RegistryAccessRule>().Any(rule => rule.AccessControlType == AccessControlType.Deny && rule.IdentityReference.Equals(identity)), "Owned registry fixture has the intended explicit deny");
     PersistFixtureDacl(registryAcl!);
     using var restored = Registry.CurrentUser.OpenSubKey(Registration);
     Check(restored!.GetAccessControl().GetSecurityDescriptorSddlForm(AccessControlSections.All) == registryAcl!.GetSecurityDescriptorSddlForm(AccessControlSections.All), "Minimal permission handle restores exact fixture DACL despite denied write access");
    }
    checksCompleted = true;
   }
   else
   {
   Check(System.Diagnostics.Process.GetProcessesByName("零售通").Length == 0, "No running application can mask fault scenarios");
   var drive = new DriveInfo(Path.GetPathRoot(root)!);
   Reject(() => Program.ValidateInstallDirectory(target, drive.AvailableFreeSpace + 1, false), "Insufficient space rejected");
   Check(!Directory.Exists(target), "Space rejection creates no target");
   var protectedParent = Path.Combine(root, "readonly"); Directory.CreateDirectory(protectedParent);
   var parentInfo = new DirectoryInfo(protectedParent);
   var acl = parentInfo.GetAccessControl(AccessControlSections.Access);
   var originalDacl = acl.GetSecurityDescriptorSddlForm(AccessControlSections.Access);
   var denied = new DirectorySecurity(); denied.SetSecurityDescriptorSddlForm(originalDacl, AccessControlSections.Access);
   denied.AddAccessRule(new FileSystemAccessRule(identity, FileSystemRights.CreateFiles | FileSystemRights.CreateDirectories | FileSystemRights.WriteData, InheritanceFlags.ContainerInherit | InheritanceFlags.ObjectInherit, PropagationFlags.None, AccessControlType.Deny));
   try { parentInfo.SetAccessControl(denied); Reject(() => Program.Install(Options(Path.Combine(protectedParent, "app"))), "Real parent ACL write refusal rejects install"); Check(!Directory.Exists(Path.Combine(protectedParent,"app")), "ACL refusal leaves no published target"); }
   finally
   {
    var restoreDacl = new DirectorySecurity(); restoreDacl.SetSecurityDescriptorSddlForm(originalDacl, AccessControlSections.Access);
    parentInfo.SetAccessControl(restoreDacl);
   }
   Check(parentInfo.GetAccessControl(AccessControlSections.Access).GetSecurityDescriptorSddlForm(AccessControlSections.Access) == originalDacl, "Own parent fixture DACL restored exactly without requesting SACL privileges");
   using(var key = Registry.CurrentUser.CreateSubKey(Registration, true))
   {
    createdRegistry = true; key.SetValue("fixture", "keep", RegistryValueKind.String);
    using var child = key.CreateSubKey("fixture-child"); child.SetValue("sentinel", "keep-child");
    registryAcl = key.GetAccessControl();
   }
   Reject(() => Program.Install(Options(target, true), new StageAction(() => throw new IOException("Injected before registry writes"))), "Published failure before registration rejected");
   using(var key = Registry.CurrentUser.OpenSubKey(Registration))
   {
    Check((string?)key?.GetValue("fixture") == "keep", "Failure restores original registration value");
    using var child = key?.OpenSubKey("fixture-child");
    Check((string?)child?.GetValue("sentinel") == "keep-child", "Failure before registry write preserves original registration subtree");
   }
   Check(!Directory.Exists(target), "Published failure rolls back program target");
   {
    var deniedRegistry = new RegistrySecurity(); deniedRegistry.SetSecurityDescriptorSddlForm(registryAcl!.GetSecurityDescriptorSddlForm(AccessControlSections.All));
    deniedRegistry.AddAccessRule(new RegistryAccessRule(identity, RegistryRights.SetValue | RegistryRights.CreateSubKey | RegistryRights.Delete, AccessControlType.Deny)); PersistFixtureDacl(deniedRegistry);
   }
   Reject(() => Program.Install(Options(target, true)), "Real registry ACL write refusal rejects install");
   Check(!Directory.Exists(target), "Registry failure rolls back program files");
   using(var key = Registry.CurrentUser.OpenSubKey(Registration))
   {
    Check((string?)key?.GetValue("fixture") == "keep", "Registry refusal preserves existing value");
    using var child = key?.OpenSubKey("fixture-child"); Check((string?)child?.GetValue("sentinel") == "keep-child", "Registry refusal preserves existing subtree");
   }
   // Keep a program file open to force a real rollback failure, then preserve manifest for recovery.
   PersistFixtureDacl(registryAcl!);
   FileStream? locked = null;
   try { Reject(() => Program.Install(Options(target), new StageAction(() => { locked = new FileStream(Path.Combine(target, "零售通.exe"), FileMode.Open, FileAccess.Read, FileShare.Read); throw new IOException("Injected locked rollback"); })), "Locked rollback reports failure"); Check(File.Exists(Path.Combine(target,"install-manifest.json")) && File.Exists(Path.Combine(target,"零售通.exe")), "Locked rollback preserves owned file and recovery manifest"); }
   finally { locked?.Dispose(); if(Directory.Exists(target)) Directory.Delete(target,true); }
   var external = Path.Combine(root, "external"); Directory.CreateDirectory(external); File.WriteAllText(Path.Combine(external,"sentinel"),"keep");
   Reject(() => Program.Install(Options(target), new StageAction(() => { var moved=target+"-owned"; Directory.Move(target,moved); using var process=System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo("cmd.exe",$"/c mklink /J \"{target}\" \"{external}\""){UseShellExecute=false,CreateNoWindow=true,RedirectStandardOutput=true}); process!.WaitForExit(); if(process.ExitCode!=0)throw new Exception("junction fixture failed"); throw new IOException("Injected junction replacement during rollback"); })), "Publication-time junction replacement rejected by rollback");
   Check(File.ReadAllText(Path.Combine(external,"sentinel"))=="keep" && Directory.EnumerateFileSystemEntries(external).Count()==1,"Concurrent replacement does not delete outside fixture");
   Directory.Delete(target); Directory.Delete(target+"-owned",true);
   var verify = new Options { VerifyOnly=true, InstallDirectory=target, NoRegistry=true, CreateStartMenuShortcut=false, CreateDesktopShortcut=false };
   Program.Install(verify); Check(!Directory.Exists(target),"Verify-only does not publish selected target");
   checksCompleted = true;
   }
  }
  catch(Exception error) { errors.Add(error.ToString()); Console.Error.WriteLine(error); }
  finally
  {
   if(createdRegistry)
   {
    try
    {
     PersistFixtureDacl(registryAcl ?? throw new InvalidOperationException("Original fixture ACL was not captured"));
     Registry.CurrentUser.DeleteSubKeyTree(Registration,true);
     using var remaining = Registry.CurrentUser.OpenSubKey(Registration);
     Check(remaining is null,"Owned registry fixture removed and verified");
    }
    catch(Exception error){errors.Add("Fixture registry cleanup failed: "+error);Console.Error.WriteLine(errors[^1]);}
   }
   try
   {
    if(Directory.Exists(target) && (File.GetAttributes(target)&FileAttributes.ReparsePoint)!=0) Directory.Delete(target);
    if(Directory.Exists(root)) Directory.Delete(root,true);
   }
   catch(Exception error){errors.Add("Fixture directory cleanup failed: "+error);Console.Error.WriteLine(errors[^1]);}
  }
  var passed = checksCompleted && errors.Count == 0;
  File.WriteAllText(Path.Combine(output,"installer-faults.json"),JsonSerializer.Serialize(new{status=passed ? "passed" : "failed",errors,checks=Checks},new JsonSerializerOptions{WriteIndented=true}));
  Console.WriteLine($"RESULT {Checks.Count} checks, {(passed ? "passed" : "failed")}");
  return passed ? 0 : 1;
 }
}
