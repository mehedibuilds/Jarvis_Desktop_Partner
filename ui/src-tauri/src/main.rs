// Hide the extra console window on Windows release builds.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::path::PathBuf;

/// The brain writes a random token to ~/.jarvis/token (readable only by you).
/// The app reads it here, so you never copy it by hand.
#[tauri::command]
fn read_token() -> Result<String, String> {
    let home = std::env::var("USERPROFILE")
        .or_else(|_| std::env::var("HOME"))
        .map_err(|_| "home folder not found".to_string())?;
    let path: PathBuf = [home.as_str(), ".jarvis", "token"].iter().collect();
    std::fs::read_to_string(&path)
        .map(|t| t.trim().to_string())
        .map_err(|_| "token file not found: start the brain first (python -m brain.serve)".to_string())
}

fn main() {
    tauri::Builder::default()
        .invoke_handler(tauri::generate_handler![read_token])
        .run(tauri::generate_context!())
        .expect("error while running Jarvis");
}
