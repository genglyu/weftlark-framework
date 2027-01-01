use rutis::host::{CtxHost, DisposeWaitError, ErrorKind, FiberState, FiberView};
use rutis::{Ctx, Error, Plugin};
use std::future::IntoFuture;
use std::sync::Arc;
use std::sync::atomic::{AtomicUsize as Count, Ordering::SeqCst};
use std::time::Duration;
use tokio::sync::Notify;
use tokio::time::timeout;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Test {
    Normal,
    Before,
    After,
    ProviderError,
    ConsumerError,
    ConsumerHold,
}

#[derive(Default)]
struct Signals {
    entered: Notify,
    resume: Notify,
    provider: Count,
    consumer: Count,
}

struct Device {
    id: usize,
    calls: Count,
    test: Test,
    events: Arc<Signals>,
}

impl Device {
    fn ping(&self) -> usize {
        self.calls.fetch_add(1, SeqCst);
        self.id
    }

    async fn cleanup(self: Arc<Self>, provider: bool) -> rutis::Result {
        let events = &self.events;
        let counter = if provider {
            &events.provider
        } else {
            &events.consumer
        };
        counter.fetch_add(1, SeqCst);
        match (self.test, provider) {
            (Test::Before | Test::After, true) | (Test::ConsumerHold, false) => {
                events.entered.notify_one();
                events.resume.notified().await;
            }
            (Test::ProviderError, true) | (Test::ConsumerError, false) => {
                return Err(Error::msg("injected cleanup failure"));
            }
            _ => (),
        }
        Ok(())
    }
}

struct Provider(Arc<Device>);
impl Plugin for Provider {
    type Deps = ();
    async fn apply(&self, ctx: &Ctx, (): ()) -> rutis::Result {
        // Cleanup in LIFO order, on opposite sides of service withdrawal.
        if self.0.test == Test::After {
            ctx.effect(|| self.0.clone().cleanup(true))?;
        }
        ctx.provide_as::<Device>(self.0.clone())?;
        if self.0.test != Test::After {
            ctx.effect(|| self.0.clone().cleanup(true))?;
        }
        Ok(())
    }
}

struct Route(Arc<Device>);
struct Consumer;
impl Plugin for Consumer {
    type Deps = Arc<Device>;
    async fn apply(&self, ctx: &Ctx, device: Self::Deps) -> rutis::Result {
        ctx.provide(Route(device.clone()))?;
        ctx.effect(|| device.cleanup(false))?;
        Ok(())
    }
}

struct Other;
struct Heartbeat(Count);
impl Plugin for Other {
    type Deps = ();
    async fn apply(&self, ctx: &Ctx, (): ()) -> rutis::Result {
        ctx.provide(Heartbeat(Count::new(0)))?;
        Ok(())
    }
}

fn mount(root: &Ctx, id: usize, test: Test, events: &Arc<Signals>) -> FiberView {
    root.plugin(Provider(Arc::new(Device {
        id,
        calls: Count::new(0),
        test,
        events: events.clone(),
    })))
}

async fn setup() -> (Ctx, FiberView, Arc<Heartbeat>, Arc<Count>) {
    let errors = Arc::new(Count::new(0));
    let sink = errors.clone();
    let root = Ctx::root_with_sink(
        tokio::runtime::Handle::current(),
        Arc::new(move |e| {
            if e.to_string().contains("injected cleanup failure") {
                sink.fetch_add(1, SeqCst);
            }
            eprintln!("rutis sink: {e}");
        }),
    );
    let consumer = root.plugin(Consumer);
    (&consumer).await.unwrap();
    assert_eq!(consumer.state().state, FiberState::Pending);
    root.plugin(Other).await.unwrap();
    let other = root.get::<Heartbeat>().unwrap();
    (root, consumer, other, errors)
}

fn pulse(root: &Ctx, other: &Arc<Heartbeat>) {
    let current = root.get::<Heartbeat>().unwrap();
    assert!(Arc::ptr_eq(other, &current));
    current.0.fetch_add(1, SeqCst);
}

async fn cycles() {
    let (ctx, consumer, other, errors) = setup().await;
    let events = Arc::new(Signals::default());
    let mut saved = None::<Arc<Device>>;
    const N: usize = 2000;
    for id in 1..=N {
        let p = mount(&ctx, id, Test::Normal, &events);
        (&p).await.unwrap();
        (&consumer).await.unwrap();
        assert_eq!(consumer.state().state, FiberState::Active);
        let endpoint = ctx.get::<Device>().unwrap();
        assert!(Arc::ptr_eq(&ctx.get::<Route>().unwrap().0, &endpoint));
        assert_eq!(endpoint.ping(), id);
        if let Some(old) = saved.take() {
            assert_eq!(old.ping(), id - 1);
            assert_eq!(old.calls.load(SeqCst), 3);
            assert_eq!(endpoint.calls.load(SeqCst), 1);
        }
        pulse(&ctx, &other);
        p.dispose().await.unwrap();
        (&consumer).await.unwrap();
        assert_eq!(consumer.state().state, FiberState::Pending);
        assert!(ctx.get::<Device>().is_none() && ctx.get::<Route>().is_none());
        assert_eq!(endpoint.ping(), id);
        pulse(&ctx, &other);
        assert_eq!(events.provider.load(SeqCst), id);
        assert_eq!(events.consumer.load(SeqCst), id);
        saved = Some(endpoint);
    }
    ctx.shutdown().await.unwrap();
    assert_eq!(errors.load(SeqCst), 0);
    println!(
        "swaps={} activations={N} withdrawals={N} provider_clean={N} consumer_clean={N} raw_old_after_close={N} raw_old_after_swap={} other={}",
        N - 1,
        N - 1,
        other.0.load(SeqCst)
    );
}

async fn check(test: Test) {
    let (ctx, consumer, other, errors) = setup().await;
    let events = Arc::new(Signals::default());
    let a = mount(&ctx, 1, test, &events);
    (&a).await.unwrap();
    (&consumer).await.unwrap();
    let old = ctx.get::<Device>().unwrap();
    assert_eq!(ctx.get::<Route>().unwrap().0.ping(), 1);
    let mut b = None;
    if matches!(test, Test::Before | Test::After | Test::ConsumerHold) {
        let waiting = a.dispose_with_timeout(Duration::from_millis(10));
        events.entered.notified().await;
        assert!(matches!(
            waiting.await,
            Err(DisposeWaitError::TimedOut { .. })
        ));
        pulse(&ctx, &other);
        let root_id = ctx.get::<Device>().map(|d| d.ping());
        let route_id = ctx.get::<Route>().map(|r| r.0.ping());
        let early = mount(&ctx, 2, Test::Normal, &Arc::default());
        let outcome = timeout(Duration::from_millis(100), (&early).into_future()).await;
        let result = match &outcome {
            Ok(Ok(())) => "ok",
            Ok(Err(e)) if matches!(&**e, ErrorKind::ServiceExists(_)) => "duplicate",
            Ok(Err(e)) => panic!("unexpected error: {e}"),
            Err(_) => "timed_out",
        };
        let settled = timeout(Duration::from_millis(10), (&consumer).into_future()).await;
        assert_eq!(settled.is_err(), test == Test::ConsumerHold);
        if let Ok(settled) = settled {
            settled.unwrap();
        }
        assert_eq!(a.state().state, FiberState::Unloading);
        println!(
            "{test:?} held old={:?} root={root_id:?} route={route_id:?} early_B={result} now={:?} route_now={:?}",
            a.state().state,
            ctx.get::<Device>().map(|d| d.ping()),
            ctx.get::<Route>().map(|r| r.0.ping())
        );
        events.resume.notify_one();
        b = Some(early);
    }
    let first = a.dispose().await;
    let again = a.dispose().await;
    let same = match (&first, &again) {
        (Ok(()), Ok(())) => true,
        (Err(x), Err(y)) => Arc::ptr_eq(x, y),
        _ => false,
    };
    pulse(&ctx, &other);
    assert!(same);
    assert_eq!(events.provider.load(SeqCst), 1);
    assert_eq!(events.consumer.load(SeqCst), 1);
    assert_eq!(first.is_err(), test == Test::ProviderError);
    assert_eq!(
        errors.load(SeqCst),
        usize::from(test == Test::ConsumerError)
    );
    let b = b.unwrap_or_else(|| mount(&ctx, 2, Test::Normal, &Arc::default()));
    let restart = (&b).await.is_err();
    if restart {
        b.restart().await.unwrap();
    }
    (&consumer).await.unwrap();
    assert_eq!(ctx.get::<Device>().unwrap().ping(), 2);
    assert_eq!(ctx.get::<Route>().unwrap().0.ping(), 2);
    assert_eq!(old.ping(), 1);
    pulse(&ctx, &other);
    println!(
        "{test:?} A={:?} dispose_err={} repeated_same={same} sink_injected={} clean_A={} clean_consumer={} restarted_B={restart} route_B=2 raw_old=1 other={}",
        a.state().state,
        first.is_err(),
        errors.load(SeqCst),
        events.provider.load(SeqCst),
        events.consumer.load(SeqCst),
        other.0.load(SeqCst)
    );
    ctx.shutdown().await.unwrap();
}

#[tokio::main(flavor = "current_thread")]
async fn main() {
    cycles().await;
    for test in [
        Test::Before,
        Test::After,
        Test::ConsumerHold,
        Test::ProviderError,
        Test::ConsumerError,
    ] {
        for _ in 0..32 {
            timeout(Duration::from_secs(5), check(test)).await.unwrap();
        }
    }
}
