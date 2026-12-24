// SPDX-License-Identifier: FSL-1.1-MIT
#![windows_subsystem = "windows"]

use std::path::Path;
use std::process::ExitCode;

use mirrorhand::window::{self, Options};
use mirrorhand::words::Language;
use mirrorhand::{png, render};

fn main() -> ExitCode {
    let args: Vec<String> = std::env::args().skip(1).collect();
    if args.iter().any(|a| a == "--render") {
        return draw(&args);
    }
    let options = Options::from_env();
    let seen = options.desk.is_none();
    let Err(error) = window::run(options) else { return ExitCode::SUCCESS };
    if seen {
        window::complain(&error)
    } else {
        eprintln!("{error}")
    }
    ExitCode::FAILURE
}

/// Draws a scene into a file, without any window.
fn draw(args: &[String]) -> ExitCode {
    let after = |name: &str, n: usize| args.iter().position(|a| a == name).and_then(|i| args.get(i + n)).cloned();
    let Some((scene, file)) = after("--render", 1).zip(after("--render", 2)) else {
        eprintln!("mirrorhand --render <scene> <file.png>, with one of the scenes {}", render::names());
        return ExitCode::from(2);
    };
    let number = |name| after(name, 1).and_then(|v| v.parse().ok()).unwrap_or(1.0);
    let options = render::Options {
        scale: number("--scale"),
        size: number("--size"),
        dark: args.iter().any(|a| a == "--dark"),
        language: if args.iter().any(|a| a == "--german") { Language::German } else { Language::English },
        picture: after("--picture", 1).map(Into::into),
        desk: after("--desk", 1).map(Into::into),
    };
    if let Err(error) = render::render(&scene, &options).and_then(|p| png::save(Path::new(&file), &p)) {
        // The message of Windows is cut off where it gets long, so the names come after it.
        eprintln!("{error}\nscenes: {}", render::names());
        return ExitCode::FAILURE;
    }
    ExitCode::SUCCESS
}
