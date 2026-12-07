using System;
internal static class SessionPolicyTests {
    private static void Assert(bool value) { if (!value) throw new Exception("policy assertion"); }
    public static int Main() {
        foreach(int code in new int[]{3,260,264,516,520,772,1028,1288,1540,1796,2308}) Assert(RetryPolicy.Retry(code,0));
        foreach(int code in new int[]{0,1,2,2055,2567,2823,3335,3847,4615,5639,6919,8455}) Assert(!RetryPolicy.Retry(code,0));
        foreach(int extended in new int[]{1,2,3,4,5,6,7,8,9,10,11,12,256,768,4096}) Assert(!RetryPolicy.Retry(2308,extended));
        Assert(!RetryPolicy.Retry(3,6)); Assert(!RetryPolicy.Retry(3,7));
        Assert(RetryPolicy.Delay(0)==5); Assert(RetryPolicy.Delay(20)==300);
        Console.WriteLine("PASS: transport retry, credential failure, human takeover and bounded backoff");
        return 0;
    }
}
