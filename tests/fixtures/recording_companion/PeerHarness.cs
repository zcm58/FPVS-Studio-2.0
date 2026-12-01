using System;
using System.Threading;
using FPVS.Recording;

// Runs the shipping peer with an ephemeral port and operator file selections on stdin.
class PeerHarness {
    static void Main() {
        using (var peer = new Peer(new byte[16], 0)) {
            Console.WriteLine(peer.Port);
            var line = System.Threading.Tasks.Task.Run(() => Console.ReadLine());
            while (true) {
                peer.Tick();
                if (line.IsCompleted) {
                    string file = line.Result;
                    if (file == null) return;
                    peer.FileMonitor.Select(file);
                    line = System.Threading.Tasks.Task.Run(() => Console.ReadLine());
                }
                Thread.Sleep(25);
            }
        }
    }
}
