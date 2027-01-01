//! In-process Cordis Verus 0.2.0 probe. All side effects are memory counters.
use cordis::{App, AppError, Phase, Plugin, PluginHandle, RuntimeError, ServiceKey};
use std::sync::{
    Arc,
    atomic::{AtomicUsize, Ordering::SeqCst},
};
use tokio::sync::Notify;

const PAIRS: usize = 1000;
const FAULTS: usize = 32;
type Counter = Arc<AtomicUsize>;

struct Camera {
    generation: usize,
    calls: AtomicUsize,
}

fn key() -> ServiceKey<Camera> {
    ServiceKey::named("wrist")
}

fn camera(k: ServiceKey<Camera>, generation: usize) -> Plugin {
    Plugin::new("camera", move |setup| {
        setup.provide(
            k,
            Camera {
                generation,
                calls: 0.into(),
            },
        )?;
        Ok(())
    })
    .provides(k)
}

async fn new_app() -> App {
    let app = App::new().unwrap();
    let aux = ServiceKey::<usize>::named("aux");
    let monitor = Plugin::new("aux", move |ctx| {
        ctx.provide(aux, 42)?;
        Ok(())
    })
    .provides(aux);
    app.plugin(monitor).await.unwrap().ready().await.unwrap();
    app
}

async fn check_aux(app: &App) {
    assert_eq!(
        app.get(ServiceKey::<usize>::named("aux"))
            .await
            .unwrap()
            .as_deref(),
        Some(&42)
    );
}

async fn observe(app: &App, last: &Counter) -> PluginHandle {
    let last = last.clone();
    app.plugin(
        Plugin::with_dependencies("consumer", key()).setup(move |ctx, camera| {
            assert_eq!(last.swap(camera.generation, SeqCst), 0);
            let last = last.clone();
            ctx.on_cleanup(move || {
                assert_eq!(last.swap(0, SeqCst), camera.generation);
                Ok(())
            });
            Ok(())
        }),
    )
    .await
    .unwrap()
}

async fn churn() {
    let app = new_app().await;
    let last = Counter::default();
    let user = observe(&app, &last).await;
    user.settled().await.unwrap();
    assert_eq!(
        user.snapshot().await.unwrap().unwrap().phase,
        Phase::Inactive
    );
    for i in 1..=PAIRS {
        let a = app.plugin(camera(key(), 2 * i - 1)).await.unwrap();
        user.ready().await.unwrap();
        assert_eq!(last.load(SeqCst), 2 * i - 1);
        let old = app.get(key()).await.unwrap().unwrap();
        a.dispose().await.unwrap();
        assert_eq!(last.load(SeqCst), 0);
        assert!(app.get(key()).await.unwrap().is_none());
        check_aux(&app).await;

        let b = app.plugin(camera(key(), 2 * i)).await.unwrap();
        user.ready().await.unwrap();
        assert_ne!(a.id(), b.id());
        assert_eq!(last.load(SeqCst), 2 * i);
        a.dispose().await.unwrap(); // late repeat of the earlier disposal
        let current = app.get(key()).await.unwrap().unwrap();
        assert_eq!((old.generation, current.generation), (2 * i - 1, 2 * i));
        old.calls.fetch_add(1, SeqCst); // plain value copied out of the registry
        assert_eq!((old.calls.load(SeqCst), current.calls.load(SeqCst)), (1, 0));
        b.dispose().await.unwrap();
        assert_eq!(last.load(SeqCst), 0);
        assert!(app.get(key()).await.unwrap().is_none());
        check_aux(&app).await;
        if i == 1 || i % 100 == 0 {
            let stats = app.snapshot().await.unwrap().storage;
            assert_eq!(
                (
                    stats.registered_plugins,
                    stats.live_bindings,
                    stats.published_values
                ),
                (2, 0, 1)
            );
            println!("pairs={i} {stats:?}");
        }
    }
    assert!(app.cleanup_errors().await.unwrap().is_empty());
    app.shutdown().await.unwrap();
}

async fn conflict(app: &App, generation: usize) {
    let attempt = app.plugin(camera(key(), generation)).await;
    assert!(matches!(
        attempt,
        Err(AppError::Runtime(RuntimeError::Kernel(reason))) if reason == "Conflict"
    ));
}

async fn identities() {
    let app = new_app().await;
    let last = Counter::default();
    let user = observe(&app, &last).await;
    let a = app.plugin(camera(key(), 1)).await.unwrap();
    user.ready().await.unwrap();
    let old = app.get(key()).await.unwrap().unwrap();
    // A fresh key with identical text is independent of the canonical key.
    let other_key = ServiceKey::new("wrist");
    let other = app.plugin(camera(other_key, 2)).await.unwrap();
    other.ready().await.unwrap();
    assert_eq!(app.get(other_key).await.unwrap().unwrap().generation, 2);
    assert_eq!(last.load(SeqCst), 1);
    conflict(&app, 3).await;
    a.update_plugin(camera(key(), 4)).await.unwrap();
    user.ready().await.unwrap();
    let binding = user.snapshot().await.unwrap().unwrap().committed;
    assert_eq!(binding[0].provider, a.id());
    assert_eq!((old.generation, last.load(SeqCst)), (1, 4));
    assert_eq!(app.get(key()).await.unwrap().unwrap().generation, 4);
    println!(
        "same_label_other_key=independent same_key=conflict update_same_provider=true old=1 new=4"
    );
    app.shutdown().await.unwrap();
}

async fn fault(retryable: bool) {
    let app = new_app().await;
    let a = app.plugin(camera(key(), 1)).await.unwrap();
    let entered = Arc::new(Notify::new());
    let gate = Arc::new(Notify::new());
    let attempts = Counter::default();
    let succeeded = Counter::default();
    let (e, g, n, s) = (
        entered.clone(),
        gate.clone(),
        attempts.clone(),
        succeeded.clone(),
    );
    let user = app
        .plugin(
            Plugin::with_dependencies("consumer", key()).setup(move |ctx, cam| {
                if cam.generation != 1 {
                    return Ok(());
                }
                let (e, g, n, s) = (e.clone(), g.clone(), n.clone(), s.clone());
                let bound = ctx.to_async();
                let cleanup = move || {
                    let (e, g, n, bound) = (e.clone(), g.clone(), n.clone(), bound.clone());
                    async move {
                        assert_eq!(bound.get(key())?.generation, 1);
                        if n.fetch_add(1, SeqCst) == 0 {
                            e.notify_one();
                            g.notified().await;
                            return Err("injected".into());
                        }
                        Ok(())
                    }
                };
                if retryable {
                    ctx.on_cleanup_retryable_async(cleanup)
                } else {
                    ctx.on_cleanup_async(cleanup)
                }
                ctx.on_cleanup(move || {
                    s.fetch_add(1, SeqCst);
                    Ok(())
                }); // runs first, must not run twice
                Ok(())
            }),
        )
        .await
        .unwrap();
    user.ready().await.unwrap();
    let disposal = a.dispose();
    entered.notified().await;
    assert_eq!(succeeded.load(SeqCst), 1);
    let latest = Counter::default();
    let late = observe(&app, &latest).await;
    assert_eq!(
        late.snapshot().await.unwrap().unwrap().phase,
        Phase::Inactive
    );
    assert!(app.get(key()).await.unwrap().is_none());
    assert_eq!(a.snapshot().await.unwrap().unwrap().phase, Phase::Unloading);
    conflict(&app, 2).await;
    check_aux(&app).await;
    gate.notify_one();
    let result = disposal.await;
    check_aux(&app).await;
    assert_eq!(attempts.load(SeqCst), 1);
    assert_eq!(latest.load(SeqCst), 0);
    assert!(app.get(key()).await.unwrap().is_none());
    assert!(matches!(
        &app.cleanup_errors().await.unwrap()[..],
        [RuntimeError::Cleanup { plugin, error }]
            if *plugin == user.id() && error.message() == "injected"
    ));
    if retryable {
        assert!(matches!(
            result,
            Err(AppError::Runtime(RuntimeError::Cleanup { plugin, .. })) if plugin == user.id()
        ));
        assert_eq!(a.snapshot().await.unwrap().unwrap().phase, Phase::Unloading);
        conflict(&app, 2).await;
        user.retry_cleanup().await.unwrap();
        a.dispose().await.unwrap();
        assert_eq!(attempts.load(SeqCst), 2);
    } else {
        result.unwrap();
        assert!(a.snapshot().await.unwrap().is_none());
        assert!(user.retry_cleanup().await.is_err());
        assert_eq!(attempts.load(SeqCst), 1);
    }
    assert_eq!(succeeded.load(SeqCst), 1);
    let b = app.plugin(camera(key(), 2)).await.unwrap();
    user.ready().await.unwrap();
    late.ready().await.unwrap();
    assert_eq!(latest.load(SeqCst), 2);
    assert_eq!(
        user.snapshot().await.unwrap().unwrap().committed[0].provider,
        b.id()
    );
    assert_eq!(app.get(key()).await.unwrap().unwrap().generation, 2);
    check_aux(&app).await;
    assert!(matches!(
        app.shutdown().await,
        Err(AppError::Shutdown(s))
            if s.lifecycle.is_none() && s.setup.is_empty() && s.cleanup.len() == 1
    ));
}

#[tokio::main(flavor = "current_thread")]
async fn main() {
    identities().await;
    for retryable in [false, true] {
        for _ in 0..FAULTS {
            fault(retryable).await;
        }
        println!(
            "retryable={retryable} trials={FAULTS} pending_conflict={FAULTS} disposal_ok={} retained={} retry_ok={} B_bound={FAULTS} new_consumer_waited={FAULTS} aux_reads={} shutdown_cleanup_history={FAULTS}",
            if retryable { 0 } else { FAULTS },
            if retryable { FAULTS } else { 0 },
            if retryable { FAULTS } else { 0 },
            3 * FAULTS
        );
    }
    churn().await;
    println!(
        "pairs={PAIRS} cycles={} stale_local_mutations={PAIRS} unaffected_replacement={PAIRS} aux_reads={} OK",
        PAIRS * 2,
        PAIRS * 2
    );
}
