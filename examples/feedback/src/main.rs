use example_feedback::{Case, RunError, run};

fn main() -> Result<(), RunError> {
    println!("case\tmm\twrites\tacks\tasks\tphase\tcause\toutcome");
    for case in Case::ALL {
        let r = run(case, ())?;
        let s = r.status;
        println!(
            "{}\t{}\t{}\t{}\t{}\t{}\t{}\t{}",
            case.name(),
            r.mm,
            r.writes,
            r.acks,
            r.asks,
            s.phase,
            s.cause,
            s.outcome
        );
        if let Some(gap) = r.inspection.gap {
            eprintln!("{} position evidence unavailable ({gap:?})", case.name());
        }
    }
    Ok(())
}
