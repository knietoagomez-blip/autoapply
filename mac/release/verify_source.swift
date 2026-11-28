// verify-source: checks a HandsOff source archive against the release public key.
// Usage: verify-source <public-key-base64> <file> <signature-base64-file>
// Exit 0 only when the Ed25519 signature is valid for the file's exact bytes. Anything else
// (bad key, unreadable file, malformed or wrong signature) exits non-zero.
// Built by build.sh for both Mac architectures into HandsOff.app/Contents/Resources/.
import CryptoKit
import Foundation

func fail(_ message: String, _ code: Int32 = 1) -> Never {
    FileHandle.standardError.write(Data(("verify-source: " + message + "\n").utf8))
    exit(code)
}

let args = CommandLine.arguments
guard args.count == 4 else { fail("usage: verify-source <public-key-base64> <file> <signature-base64-file>", 2) }
let trim = CharacterSet.whitespacesAndNewlines
guard let keyData = Data(base64Encoded: args[1].trimmingCharacters(in: trim)), keyData.count == 32,
      let key = try? Curve25519.Signing.PublicKey(rawRepresentation: keyData) else {
    fail("the public key is not a base64 Ed25519 key")
}
guard let file = FileManager.default.contents(atPath: args[2]) else { fail("can't read \(args[2])") }
guard let sigText = try? String(contentsOfFile: args[3], encoding: .utf8),
      let signature = Data(base64Encoded: sigText.trimmingCharacters(in: trim)), signature.count == 64 else {
    fail("the signature file is not a base64 Ed25519 signature")
}
guard key.isValidSignature(signature, for: file) else { fail("the signature does not match") }
exit(0)
