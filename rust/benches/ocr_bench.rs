//! OCR Benchmarks for orbit_bot_rust
//! Run: cargo bench --features ocr --bench ocr_bench

use criterion::{black_box, criterion_group, criterion_main, Criterion, BenchmarkId};
use orbit_bot_rust::{ocr_image, OcrConfig};
use std::path::PathBuf;

fn get_test_image_path() -> PathBuf {
    // Use a small test image from the project or generate one
    let mut path = PathBuf::from(env!("CARGO_MANIFEST_DIR"));
    path.push("..");
    path.push("data");
    path.push("tessdata");
    path.push("test_image.png");
    
    // If test image doesn't exist, create a simple one
    if !path.exists() {
        create_test_image(&path);
    }
    path
}

fn create_test_image(path: &PathBuf) {
    use image::{DynamicImage, ImageBuffer, Luma, Rgb};
    use std::fs;
    
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent).ok();
    }
    
    // Create a simple test image with text-like patterns
    let width = 400;
    let height = 200;
    let mut img = ImageBuffer::new(width, height);
    
    // White background with black text-like rectangles
    for y in 0..height {
        for x in 0..width {
            let pixel = if (y > 50 && y < 80 && x > 50 && x < 350) ||
                           (y > 100 && y < 130 && x > 50 && x < 300) ||
                           (y > 150 && y < 180 && x > 50 && x < 250) {
                Luma([0u8])  // Black "text"
            } else {
                Luma([255u8]) // White background
            };
            img.put_pixel(x, y, pixel);
        }
    }
    
    DynamicImage::ImageLuma8(img).save(path).ok();
}

fn bench_ocr_config(c: &mut Criterion) {
    let mut group = c.benchmark_group("ocr_config");
    
    let configs = vec![
        ("default", OcrConfig::default()),
        ("fast", OcrConfig {
            upscale_factor: 1.0,
            contrast_boost: 1.0,
            denoise_sigma: 0.0,
            sharpen_amount: 0.0,
            languages: "eng".to_string(),
        }),
        ("high_quality", OcrConfig {
            upscale_factor: 3.0,
            contrast_boost: 3.0,
            denoise_sigma: 2.0,
            sharpen_amount: 2.0,
            languages: "vie+eng".to_string(),
        }),
    ];
    
    let image_path = get_test_image_path().to_string_lossy().to_string();
    
    for (name, config) in configs {
        group.bench_with_input(BenchmarkId::new("ocr_image", name), &config, |b, cfg| {
            b.iter(|| {
                let _ = ocr_image(black_box(&image_path), Some(black_box(cfg.clone())));
            });
        });
    }
    
    group.finish();
}

fn bench_ocr_batch(c: &mut Criterion) {
    let mut group = c.benchmark_group("ocr_batch");
    let config = OcrConfig::default();
    
    let image_path = get_test_image_path().to_string_lossy().to_string();
    let batch_sizes = vec![1, 5, 10, 20];
    
    for size in batch_sizes {
        let paths: Vec<String> = (0..size).map(|_| image_path.clone()).collect();
        
        group.bench_with_input(BenchmarkId::new("batch", size), &paths, |b, paths| {
            b.iter(|| {
                let _ = orbit_bot_rust::ocr_batch(black_box(paths.clone()), Some(black_box(config.clone())));
            });
        });
    }
    
    group.finish();
}

criterion_group!(benches, bench_ocr_config, bench_ocr_batch);
criterion_main!(benches);