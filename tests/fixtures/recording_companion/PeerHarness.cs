using System;
using System.Threading;
using FPVS.Recording;

// Runs the shipping peer with an ephemeral port and operator file selections on stdin.
class PeerHarness {
    static void Main(string[] args) {
        // Synchronous observations let tests place a write or selection between two
        // specific samples. The default mode below exercises UDP and real timers.
        if (args.Length == 1) {
            var monitor = new RecordingMonitor { BrainVision = args[0] == "brainvision" };
            string command;
            while ((command = Console.ReadLine()) != null) {
                if (command != "sample") monitor.Select(command);
                Console.WriteLine(monitor.Sample());
            }
            return;
        }

        bool shared = args.Length == 2 && args[0] == "--folder";
        using (var peer = shared ? new Peer(new byte[16], args[1]) : new Peer(new byte[16], 0)) {
            Console.WriteLine(shared ? 0 : peer.Port);
            var line = System.Threading.Tasks.Task.Run(() => Console.ReadLine());
            while (true) {
                peer.Tick();
                if (line.IsCompleted) {
                    string file = line.Result;
                    if (file == null) return;
                    if (file == ":link") {
                        Console.WriteLine(peer.ConfirmingLink ? "checking" : peer.ConfirmationAge >= 0 ? "confirmed" : "idle");
                    } else if (file.Length == 0) {
                        // Acknowledge a fresh observation after the writer flushes.
                        peer.Tick();
                        Console.WriteLine(peer.State);
                    } else peer.FileMonitor.Select(file);
                    line = System.Threading.Tasks.Task.Run(() => Console.ReadLine());
                }
                Thread.Sleep(25);
            }
        }
    }
}
