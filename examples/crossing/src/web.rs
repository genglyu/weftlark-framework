//! Single-threaded offline demo. No host imports, driver or network access.
//! Byte-at-a-time input avoids accepting raw pointers from JavaScript.
use super::ui::{Desk, MAX_INPUT};
use std::cell::RefCell;

#[derive(Default)]
struct Local {
    desk: Option<Desk>,
    input: Vec<u8>,
    output: Vec<u8>,
}

thread_local! {static LOCAL: RefCell<Local> = RefCell::new(Local::default());}

#[unsafe(no_mangle)]
pub extern "C" fn append(byte: u8) {
    LOCAL.with_borrow_mut(|l| {
        if l.input.len() <= MAX_INPUT {
            l.input.push(byte);
        }
    })
}

/// First call initializes the session from a fresh local stream name.
/// Later calls are A2UI actions. Output is borrowed until the next dispatch.
#[unsafe(no_mangle)]
pub extern "C" fn dispatch() -> usize {
    LOCAL.with_borrow_mut(|l| {
        let input = std::mem::take(&mut l.input);
        let packet = if input.len() > MAX_INPUT {
            serde_json::json!({"error":"TooLong"})
        } else if let Some(desk) = l.desk.as_mut() {
            desk.receive(&input)
        } else if let Some(mut desk) = std::str::from_utf8(&input)
            .ok()
            .and_then(|s| Desk::new(s, false))
        {
            let frame = desk.publish();
            l.desk = Some(desk);
            frame
        } else {
            serde_json::json!({"error":"Stream"})
        };
        l.output = serde_json::to_vec(&packet).expect("finite output");
        l.output.as_ptr() as usize
    })
}

#[unsafe(no_mangle)]
pub extern "C" fn output_len() -> usize {
    LOCAL.with_borrow(|l| l.output.len())
}
