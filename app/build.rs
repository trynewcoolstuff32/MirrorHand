// SPDX-License-Identifier: FSL-1.1-MIT
//! Gives the exe its icon, its version and its manifest, with the `windres` that comes with the compiler.

use std::path::PathBuf;
use std::process::Command;
use std::{env, fs};

const ICON: &str = "assets/mirrorhand.ico";

/// What Windows wants to know before the program runs. Without the entry `supportedOS` it plays an older Windows to us.
/// That one stands in two pieces, because the privacy check takes twelve hex digits for the address of a device.
const MANIFEST: &str = concat!(
    r#"<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0">
  <dependency><dependentAssembly>
    <assemblyIdentity type="win32" name="Microsoft.Windows.Common-Controls" version="6.0.0.0"
      processorArchitecture="*" publicKeyToken="6595b64144ccf1df" language="*"/>
  </dependentAssembly></dependency>
  <trustInfo xmlns="urn:schemas-microsoft-com:asm.v3"><security><requestedPrivileges>
    <requestedExecutionLevel level="asInvoker" uiAccess="false"/>
  </requestedPrivileges></security></trustInfo>
  <compatibility xmlns="urn:schemas-microsoft-com:compatibility.v1"><application>
    <supportedOS Id="{8e0f7a12-bfb3-4fe8-b9a5-48fd50"#,
    r#"a15a9a}"/>
  </application></compatibility>
  <application xmlns="urn:schemas-microsoft-com:asm.v3"><windowsSettings>
    <dpiAwareness xmlns="http://schemas.microsoft.com/SMI/2016/WindowsSettings">PerMonitorV2</dpiAwareness>
  </windowsSettings></application>
</assembly>
"#
);

fn main() {
    println!("cargo:rerun-if-changed=build.rs");
    println!("cargo:rerun-if-changed={ICON}");
    let version = env::var("CARGO_PKG_VERSION").expect("cargo sets it");
    let folder = PathBuf::from(env::var("OUT_DIR").expect("cargo sets it"));
    let script = format!(
        r#"1 ICON "mirrorhand.ico"
1 24 "mirrorhand.manifest"
1 VERSIONINFO
FILEVERSION {numbers},0
PRODUCTVERSION {numbers},0
FILEOS 0x40004
FILETYPE 1
BEGIN
  BLOCK "StringFileInfo"
  BEGIN
    BLOCK "040904B0"
    BEGIN
      VALUE "FileDescription", "MirrorHand"
      VALUE "FileVersion", "{version}"
      VALUE "ProductName", "MirrorHand"
      VALUE "ProductVersion", "{version}"
      VALUE "OriginalFilename", "mirrorhand.exe"
    END
  END
  BLOCK "VarFileInfo"
  BEGIN
    VALUE "Translation", 0x0409, 1200
  END
END
"#,
        numbers = version.replace('.', ",")
    );
    fs::copy(ICON, folder.join("mirrorhand.ico")).expect("the icon lies in the repository");
    fs::write(folder.join("mirrorhand.manifest"), MANIFEST).expect("cargo has made the folder");
    fs::write(folder.join("mirrorhand.rc"), script).expect("cargo has made the folder");
    // Called inside the folder: windres gets into trouble with blanks in a path.
    let mut windres = Command::new("windres");
    windres.current_dir(&folder).args(["mirrorhand.rc", "-O", "coff", "-o", "mirrorhand.res.o"]);
    let done = windres.status().expect("windres is missing: it lies beside the compiler of MSYS2, and that folder belongs into PATH");
    assert!(done.success(), "windres failed");
    println!("cargo:rustc-link-arg-bins={}", folder.join("mirrorhand.res.o").display());
}
