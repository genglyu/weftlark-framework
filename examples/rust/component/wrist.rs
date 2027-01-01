//! A wrist camera and an application-defined preview. All data is in memory.
//! Neither service is a driver or an authority to move.
use weftlark_component::{Error, Host, Instance, Outcome, Phase};

type Services = Host<Box<dyn Service>>;

trait Service {
    fn read(&self) -> &'static str;
}

struct Camera(&'static str);
impl Service for Camera {
    fn read(&self) -> &'static str {
        self.0
    }
}

struct Panel;
impl Service for Panel {
    fn read(&self) -> &'static str {
        "wrist preview"
    }
}

fn plug(h: &mut Services, model: &'static str) -> Result<Instance, Error> {
    let i = h.install("wrist", &[], Box::new(Camera(model)))?;
    h.start(&i, &[])?;
    // A real adapter reports the terminal result of its own startup.
    assert_eq!(h.started(&i, true)?, Phase::Ready);
    Ok(i)
}

fn main() -> Result<(), Error> {
    let mut h = Services::new();
    let panel = h.install("preview", &["wrist"], Box::new(Panel))?;
    assert_eq!(h.select(&panel), Err(Error::Dependency));
    let a = plug(&mut h, "camera A")?;
    let proposal = h.select(&panel)?;
    assert_eq!(proposal, std::slice::from_ref(&a));
    h.start(&panel, &proposal)?;
    h.started(&panel, true)?;

    let view = h.begin(&panel)?;
    let input = h.dependencies(&panel)?[0].clone();
    let frame = h.begin(&input)?;
    println!(
        "{} uses {}",
        h.access(&view)?.read(),
        h.access(&frame)?.read()
    );
    h.finish(&frame)?;

    // Unplug the source while a preview is still pending.
    h.retire(&a)?;
    assert!(h.access(&view).is_err());
    assert_eq!(h.outstanding(&a)?.consumers, [&panel]);
    assert!(h.outstanding(&panel)?.calls.contains(&view.identity().1));
    h.finish(&view)?;
    let first = h.begin_cleanup(&panel)?;
    h.cleaned(&first, Outcome::Failed)?;
    assert_eq!(h.begin_cleanup(&a), Err(Error::Busy));
    assert_eq!(plug(&mut h, "camera B"), Err(Error::Occupied));
    println!("preview closed, A retained after cleanup failure");

    // The adapter established that the unfinished cleanup can be retried.
    let retry = h.begin_cleanup(&panel)?;
    h.cleaned(&retry, Outcome::Done)?;
    let last = h.begin_cleanup(&a)?;
    h.cleaned(&last, Outcome::Done)?;
    let b = plug(&mut h, "camera B")?;
    let next = h.install("preview", &["wrist"], Box::new(Panel))?;
    assert_eq!(h.start(&next, &proposal), Err(Error::Dependency));
    let selected = h.select(&next)?;
    assert_eq!(selected, std::slice::from_ref(&b));
    h.start(&next, &selected)?;
    h.started(&next, true)?;
    let fresh = h.begin(&b)?;
    println!("new selection uses {}", h.access(&fresh)?.read());
    h.finish(&fresh)?;

    h.retire(&b)?;
    for id in [&next, &b] {
        let ticket = h.begin_cleanup(id)?;
        h.cleaned(&ticket, Outcome::Done)?;
    }
    assert_eq!(h.instances().count(), 0);
    Ok(())
}
