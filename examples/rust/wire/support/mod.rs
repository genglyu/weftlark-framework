//! Check the recorded recipe as data before accepting any input.
//! The examples never execute the file or require a Python interpreter.
use std::io;
use std::path::PathBuf;
use weftlark_wire::lock::{hash, hex};

pub fn check_source(relative: &str, expected: &str) -> io::Result<()> {
    let root = std::env::var_os("WEFTLARK_PYTHON_ROOT")
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from("."));
    let path = root.join(relative);
    let bytes = std::fs::read(&path).map_err(|err| {
        io::Error::new(
            err.kind(),
            format!(
                "Recipe {}: {err}. Run from weftlark-python or set WEFTLARK_PYTHON_ROOT",
                path.display()
            ),
        )
    })?;
    if hex(&hash(&bytes)) != expected {
        return Err(io::Error::new(
            io::ErrorKind::InvalidData,
            format!(
                "Recipe differs from the reviewed source: {}",
                path.display()
            ),
        ));
    }
    Ok(())
}
