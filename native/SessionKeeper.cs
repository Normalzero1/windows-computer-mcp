using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Drawing;
using System.IO;
using System.Net;
using System.Net.NetworkInformation;
using System.Runtime.InteropServices;
using System.Runtime.InteropServices.ComTypes;
using System.Security.Principal;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;

internal static class Vault {
    [StructLayout(LayoutKind.Sequential)] private struct Credential {
        public uint Flags, Type; public IntPtr TargetName, Comment; public long LastWritten;
        public uint BlobSize; public IntPtr Blob; public uint Persist, AttributeCount;
        public IntPtr Attributes, TargetAlias, UserName;
    }
    [DllImport("advapi32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
    private static extern bool CredRead(string target, uint type, uint flags, out IntPtr credential);
    [DllImport("advapi32.dll")] private static extern void CredFree(IntPtr buffer);
    public static Dictionary<string,object> Read(string target) {
        IntPtr p;
        if (!CredRead(target, 1, 0, out p)) throw new InvalidOperationException("CREDENTIAL_UNAVAILABLE");
        try {
            Credential c=(Credential)Marshal.PtrToStructure(p,typeof(Credential));
            if (c.BlobSize==0 || c.BlobSize>2560 || c.BlobSize%2!=0) throw new InvalidDataException();
            string value=Marshal.PtrToStringUni(c.Blob,(int)c.BlobSize/2);
            try { return Json.Read(value); }
            finally { for (int i=0;i<c.BlobSize;i++) Marshal.WriteByte(c.Blob,i,0); }
        } finally { CredFree(p); }
    }
}

internal static class Json {
    public static Dictionary<string,object> Read(string text) {
        return new JavaScriptSerializer { MaxJsonLength=16384 }.Deserialize<Dictionary<string,object>>(text);
    }
    public static void Write(string path, object data) {
        string temp=path+"."+Guid.NewGuid().ToString("N")+".tmp";
        try {
            File.WriteAllText(temp,new JavaScriptSerializer().Serialize(data),new UTF8Encoding(false));
            if (File.Exists(path)) File.Replace(temp,path,null); else File.Move(temp,path);
        } finally { if (File.Exists(temp)) File.Delete(temp); }
    }
}

// Only transport failures are retried. Credentials, policy errors and a human
// taking over the session require an explicit start from the local UI.
internal static class RetryPolicy {
    public static bool Retry(int reason, int extended) {
        if (extended!=0) return false;
        return Array.IndexOf(new int[]{3,260,264,516,520,772,1028,1288,1540,1796,2308},reason)>=0;
    }
    public static int Delay(int attempts) { return Math.Min(300,5*(1<<Math.Min(6,Math.Max(0,attempts)))); }
}

[ComVisible(true), Guid("336D5562-EFA8-482E-8CB3-C5C0FC7A7DB6"), InterfaceType(ComInterfaceType.InterfaceIsIDispatch)]
public interface IRdpEvents {
    [DispId(2)] void OnConnected();
    [DispId(3)] void OnLoginComplete();
    [DispId(4)] void OnDisconnected(int reason);
    [DispId(10)] void OnFatalError(int code);
    [DispId(12)] void OnRemoteDesktopSizeChange(int width,int height);
    [DispId(18)] void OnAuthenticationWarningDisplayed();
    [DispId(19)] void OnAuthenticationWarningDismissed();
    [DispId(22)] void OnLogonError(int code);
}

[ComVisible(true), ClassInterface(ClassInterfaceType.None)]
public sealed class RdpEvents : IRdpEvents {
    internal KeeperForm Owner;
    public void OnConnected(){Owner.Connected();}
    public void OnLoginComplete(){Owner.LoggedIn();}
    public void OnDisconnected(int reason){Owner.Disconnected(reason);}
    public void OnFatalError(int code){Owner.Pause("RDP_ERROR_"+code);}
    public void OnRemoteDesktopSizeChange(int width,int height){Owner.RemoteSizeChanged(width,height);}
    public void OnAuthenticationWarningDisplayed(){Owner.Attention("서버 인증서를 세션 창에서 확인하세요.");}
    public void OnAuthenticationWarningDismissed(){}
    public void OnLogonError(int code){
        if (code==-2) return;
        Owner.Attention("Windows 로그인을 확인하세요. 코드: "+code);
        Owner.Pause("로그인 또는 세션 선택에 확인이 필요합니다. 코드: "+code);
    }
}

internal sealed class RdpHost : AxHost {
    public RdpHost():base("8B918B82-7985-4C24-89DF-C33AD2BBFBCD"){}
    public object ControlObject { get { return GetOcx(); } }
}

internal sealed class KeeperForm : Form {
    private readonly string path, runId=Guid.NewGuid().ToString("N");
    private readonly Dictionary<string,object> profile;
    private readonly RdpHost host=new RdpHost();
    private readonly System.Windows.Forms.Timer timer=new System.Windows.Forms.Timer();
    private readonly NotifyIcon tray=new NotifyIcon();
    private IConnectionPoint point;
    private RdpEvents sink;
    private int cookie, attempts, width, height;
    private bool exiting, paused, foreground, selfTest;
    private string state="STARTING", message="FHD 세션 도우미 시작 중";
    private DateTime retryAt=DateTime.MaxValue, connectingAt=DateTime.MaxValue;
    public int Outcome { get; private set; }
    private dynamic Client { get { return host.ControlObject; } }
    protected override bool ShowWithoutActivation { get { return !foreground; } }
    public KeeperForm(string filename, Dictionary<string,object> data, bool test) {
        path=filename; profile=data; selfTest=test;
        Text="Windows Computer MCP · FHD 세션";
        StartPosition=FormStartPosition.Manual;
        FormBorderStyle=FormBorderStyle.SizableToolWindow;
        ClientSize=new Size(960,540);
        Background();
        ((ISupportInitialize)host).BeginInit();
        host.Dock=DockStyle.Fill; Controls.Add(host);
        ((ISupportInitialize)host).EndInit();
        timer.Interval=1000; timer.Tick+=Tick;
        Shown+=delegate { BeginInvoke((Action)Initialize); };
        Resize+=delegate { if (WindowState==FormWindowState.Minimized) Background(); };
        FormClosing+=delegate(object sender,FormClosingEventArgs e) {
            if (!exiting && e.CloseReason==CloseReason.UserClosing) { e.Cancel=true; Background(); }
        };
    }
    private void Initialize() {
        try {
            object ocx=host.ControlObject;
            Guid iid=typeof(IRdpEvents).GUID;
            ((IConnectionPointContainer)ocx).FindConnectionPoint(ref iid,out point);
            sink=new RdpEvents { Owner=this }; point.Advise(sink,out cookie);
            Configure();
            if (selfTest) {
                if ((int)Client.DesktopWidth!=1920 || (int)Client.DesktopHeight!=1080) throw new InvalidOperationException();
                Write("SELF_TEST_OK","ActiveX 초기화 및 FHD/NLA/인증 설정 확인. 연결은 시도하지 않았습니다.");
                exiting=true; Close(); return;
            }
            var menu=new ContextMenuStrip();
            menu.Items.Add("세션 보기",null,delegate { Foreground(); });
            menu.Items.Add("배경에서 유지",null,delegate { Background(); });
            menu.Items.Add("연결 다시 시도",null,delegate { Resume(); });
            menu.Items.Add("세션 유지 중지",null,delegate { Stop(); });
            tray.Icon=SystemIcons.Application; tray.Text="Windows Computer MCP · FHD";
            tray.ContextMenuStrip=menu; tray.DoubleClick+=delegate { Foreground(); }; tray.Visible=true;
            timer.Start(); Connect();
        } catch(Exception e) {
            Outcome=1;
            Write("ERROR","세션 구성요소를 시작할 수 없습니다. "+(selfTest ? e.ToString() : e.GetType().Name));
            exiting=true; Close();
        }
    }
    private void Configure() {
        Client.Server=(string)profile["host"];
        Client.DesktopWidth=1920; Client.DesktopHeight=1080; Client.ColorDepth=32;
        dynamic advanced=Client.AdvancedSettings9;
        advanced.RDPPort=Convert.ToInt32(profile["port"]);
        advanced.SmartSizing=true;
        advanced.EnableCredSspSupport=true;
        advanced.AuthenticationLevel=2; // Prompt on untrusted certificate; never silently accept.
        advanced.EnableAutoReconnect=false; // Our policy distinguishes takeover and bad credentials.
        advanced.RedirectDrives=false; advanced.RedirectPrinters=false;
        advanced.RedirectPorts=false; advanced.RedirectSmartCards=false;
        advanced.RedirectClipboard=false;
        advanced.AudioRedirectionMode=2;
    }
    private void Connect() {
        retryAt=DateTime.MaxValue;
        if (exiting || paused) return;
        try {
            Configure();
            var secret=Vault.Read((string)profile["credential_target"]);
            try {
                Client.UserName=(string)secret["username"];
                Client.Domain=(string)secret["domain"];
                Client.AdvancedSettings9.ClearTextPassword=(string)secret["password"];
                connectingAt=DateTime.UtcNow;
                Write("CONNECTING","1920×1080 RDP 세션 연결 중"); Client.Connect();
            } finally { secret.Clear(); }
        } catch(Exception e) { Pause("계정 저장소 또는 RDP 설정을 확인하세요. "+e.GetType().Name); }
    }
    public void Connected(){Write("AUTHENTICATING","연결됨 · Windows 로그인 확인 중");}
    public void LoggedIn(){
        connectingAt=DateTime.MaxValue; attempts=0; paused=false;
        width=(int)Client.DesktopWidth; height=(int)Client.DesktopHeight;
        Write(width==1920 && height==1080 ? "CONNECTED_FHD" : "CONNECTED_OTHER_SIZE",
              "RDP 로그인 완료. MCP의 화면 준비 여부는 서버 상태에서 확인하세요.");
    }
    public void RemoteSizeChanged(int w,int h){
        width=w; height=h;
        if (state.StartsWith("CONNECTED")) Write(w==1920 && h==1080 ? "CONNECTED_FHD" : "CONNECTED_OTHER_SIZE",
            w==1920 && h==1080 ? "FHD RDP 연결 유지 중" : "서버에서 다른 해상도를 적용했습니다. 세션을 확인하세요.");
    }
    public void Disconnected(int reason){
        connectingAt=DateTime.MaxValue;
        if (exiting) return;
        int extended=0;
        try { extended=(int)Client.ExtendedDisconnectReason; } catch {}
        if (!paused && RetryPolicy.Retry(reason,extended)) {
            int delay=RetryPolicy.Delay(attempts++); retryAt=DateTime.UtcNow.AddSeconds(delay);
            Write("RETRY_WAIT","네트워크 연결 끊김 · "+delay+"초 후 재시도 ("+reason+"/"+extended+")");
        } else Pause("연결 중단 · 계정, 정책 또는 다른 접속을 확인 후 다시 시작하세요. ("+reason+"/"+extended+")");
    }
    public void Pause(string reason){paused=true; retryAt=DateTime.MaxValue; connectingAt=DateTime.MaxValue; Write("NEEDS_ATTENTION",reason);}
    public void Attention(string reason){Foreground(); Write("NEEDS_ATTENTION",reason);}
    private void Resume(){
        if ((int)Client.Connected!=0) { Foreground(); return; }
        paused=false; attempts=0; Connect();
    }
    private bool Command(string suffix){
        string file=Path.ChangeExtension(path,suffix);
        if (!File.Exists(file)) return false;
        try {
            var data=Json.Read(File.ReadAllText(file)); File.Delete(file);
            return data.ContainsKey("run_id") && (string)data["run_id"]==runId;
        } catch { return false; }
    }
    private void Tick(object sender,EventArgs e){
        if (Command("stop")) { Stop(); return; }
        if (Command("show")) Foreground();
        if (Command("resume")) Resume();
        if (DateTime.UtcNow>=retryAt) Connect();
        if (connectingAt!=DateTime.MaxValue && DateTime.UtcNow-connectingAt>TimeSpan.FromSeconds(90)) {
            Pause("연결이 완료되지 않았습니다. 세션 창에서 인증 또는 네트워크 상태를 확인하세요.");
            Foreground();
        }
        Write(state,message);
    }
    private void Foreground(){foreground=true; ShowInTaskbar=true; Location=new Point(80,80); WindowState=FormWindowState.Normal; Show(); Activate();}
    private void Background(){
        foreground=false; ShowInTaskbar=false; WindowState=FormWindowState.Normal;
        // Keep a visible, non-minimized ActiveX host outside the virtual desktop.
        // No global mstsc registry changes or suppression of authentication prompts.
        Rectangle bounds=SystemInformation.VirtualScreen;
        Location=new Point(bounds.Left-ClientSize.Width-100,bounds.Top);
    }
    private void Stop(){exiting=true; timer.Stop(); try { if ((int)Client.Connected!=0) Client.Disconnect(); } catch {} Close();}
    private void Write(string value,string detail){
        state=value; message=detail;
        Json.Write(Path.ChangeExtension(path,"status"),new {
            run_id=runId, pid=System.Diagnostics.Process.GetCurrentProcess().Id,
            updated=DateTimeOffset.UtcNow.ToUnixTimeSeconds(), state=state,message=message,width=width,height=height
        });
    }
    protected override void OnFormClosed(FormClosedEventArgs e){
        timer.Stop(); tray.Visible=false; tray.Dispose();
        if (point!=null && cookie!=0) { try {point.Unadvise(cookie);} catch {} }
        if (!selfTest) Write("STOPPED","세션 유지 종료. 서버에서 로그아웃하지 않았습니다.");
        base.OnFormClosed(e);
    }
}

internal static class Program {
    [STAThread] private static int Main(string[] args) {
        bool test=args.Length==2 && args[0]=="--self-test";
        if (args.Length!=2 || (!test && args[0]!="--profile")) return 2;
        string path=Path.GetFullPath(args[1]);
        try {
            var data=Json.Read(File.ReadAllText(path));
            string id=(string)data["id"], address=(string)data["host"];
            IPAddress ip;
            if (!Regex.IsMatch(id,"\\A[a-f0-9]{32}\\z") || Path.GetFileNameWithoutExtension(path)!=id ||
                (string)data["credential_target"]!="WindowsComputerMCP/RDP/"+id ||
                !IPAddress.TryParse(address,out ip) || ip.AddressFamily!=System.Net.Sockets.AddressFamily.InterNetwork ||
                IPAddress.IsLoopback(ip) || ip.Equals(IPAddress.Any) || Convert.ToInt32(data["port"])<1 || Convert.ToInt32(data["port"])>65535)
                throw new InvalidDataException();
            if (!test) foreach (var nic in NetworkInterface.GetAllNetworkInterfaces())
                foreach (var unicast in nic.GetIPProperties().UnicastAddresses)
                    if (unicast.Address.Equals(ip)) throw new InvalidDataException("LOCAL_TARGET");
            bool created;
            string sid=WindowsIdentity.GetCurrent().User.Value;
            using(var mutex=new Mutex(true,"Global\\WindowsComputerMCPRDP-"+sid+"-"+id,out created)) {
                if (!created) return 0;
                try {
                    Application.EnableVisualStyles(); Application.SetCompatibleTextRenderingDefault(false);
                    var form=new KeeperForm(path,data,test);
                    Application.Run(form);
                    return form.Outcome;
                } finally {mutex.ReleaseMutex();}
            }
        } catch(Exception e) {
            // Never include exception messages: providers can include credentials.
            if (File.Exists(path)) Json.Write(Path.ChangeExtension(path,"status"),new {
                updated=DateTimeOffset.UtcNow.ToUnixTimeSeconds(),state="ERROR",message="세션 도우미 오류: "+e.GetType().Name
            });
            return 1;
        }
    }
}
