import SwiftUI

struct ContentView: View {
    @State private var session = ScanSession()

    var body: some View {
        VStack(spacing: 16) {
            Text("ScanIt")
                .font(.largeTitle)
            Text(session.phase.rawValue)
                .foregroundStyle(.secondary)
        }
        .padding()
    }
}
