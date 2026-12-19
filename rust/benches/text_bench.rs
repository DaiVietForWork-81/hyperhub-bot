//! Text Processing Benchmarks for orbit_bot_rust
//! Run: cargo bench --features text --bench text_bench

use criterion::{black_box, criterion_group, criterion_main, Criterion, BenchmarkId};
use orbit_bot_rust::{text_similarity, extract_keywords};

fn bench_text_similarity(c: &mut Criterion) {
    let mut group = c.benchmark_group("text_similarity");
    
    let test_cases = vec![
        ("identical", "hello world", "hello world"),
        ("similar", "hello world", "hello world rust"),
        ("different", "hello world", "goodbye universe"),
        ("empty_vs_text", "", "hello world"),
        ("long_text", &"lorem ipsum ".repeat(100), &"lorem ipsum dolor ".repeat(100)),
    ];
    
    for (name, text1, text2) in test_cases {
        group.bench_with_input(BenchmarkId::new("jaccard", name), &(text1, text2), |b, (t1, t2)| {
            b.iter(|| {
                let _ = text_similarity(black_box(t1), black_box(t2));
            });
        });
    }
    
    group.finish();
}

fn bench_extract_keywords(c: &mut Criterion) {
    let mut group = c.benchmark_group("extract_keywords");
    
    let test_cases = vec![
        ("short", "hello world rust programming"),
        ("medium", &"rust programming language performance safety memory management ".repeat(10)),
        ("long", &"machine learning artificial intelligence deep learning neural networks training inference optimization ".repeat(20)),
        ("technical", &"async await tokio hyper reqwest serde json deserialize serialize ".repeat(15)),
    ];
    
    for (name, text) in test_cases {
        for max_kw in [5, 10, 20] {
            group.bench_with_input(
                BenchmarkId::new(format!("max_{}", max_kw), name), 
                &(text, max_kw), 
                |b, (t, k)| {
                    b.iter(|| {
                        let _ = extract_keywords(black_box(t), black_box(*k));
                    });
                }
            );
        }
    }
    
    group.finish();
}

criterion_group!(benches, bench_text_similarity, bench_extract_keywords);
criterion_main!(benches);