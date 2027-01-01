//! An ordinary application unrelated to Grove. Run with or without an A2UI client.
use std::io::{BufRead, Read, Write};
use weftlark_view::{Board, Offer, Panel, Plugin};
struct Lens;

impl Plugin<u32> for Lens {
    fn id(&self) -> &'static str {
        "lens"
    }
    fn render(&self, remaining: &u32) -> Panel {
        Panel {
            title: "取景复核".into(),
            lines: vec![format!("剩余 {} 次观察", remaining)],
            buttons: vec![
                ("look", "请求换个角度".into()),
                ("clear", "解除占用".into()),
            ],
        }
    }
}

fn main() {
    // Local demo only. A multi-host deployment needs its own unique stream IDs.
    let start = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .unwrap()
        .as_nanos();
    let mut board = Board::new(&format!("inspect.{}.{start}", std::process::id())).unwrap();
    board.mount(Lens).unwrap();
    let offer = Offer {
        actor: "station".into(),
        branch: "review".into(),
        point: "p0".into(),
        since: 0,
        until: 5,
        choices: vec!["look".into()],
    };
    let frames = board.publish(&2, Some(offer.clone())).unwrap();
    for message in frames {
        println!("{message}");
    }
    if std::env::args().any(|a| a == "--receive") {
        std::io::stdout().flush().unwrap();
        let mut line = Vec::new();
        std::io::stdin()
            .lock()
            .take(8193)
            .read_until(b'\n', &mut line)
            .unwrap();
        if line.last() == Some(&b'\n') {
            line.pop();
        }
        if line.len() > 8192 {
            eprintln!("refused TooLong");
            std::process::exit(2);
        }
        let intent = board
            .submit(&line, "station", 1, Some(&offer))
            .unwrap_or_else(|e| {
                eprintln!("refused {e:?}");
                std::process::exit(2);
            });
        assert_eq!(intent.choice, "look");
        eprintln!(
            "intent {} from {}, no device operation",
            intent.choice, intent.actor
        );
    }
    for message in board
        .publish(&2, None)
        .unwrap()
        .into_iter()
        .chain(board.close())
    {
        println!("{message}");
    }
}
