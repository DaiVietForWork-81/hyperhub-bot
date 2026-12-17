//! Orbit Bot Rust Components
//! High-performance modules for OCR, text processing, crypto, and hashing

use pyo3::prelude::*;

#[cfg(feature = "ocr")]
mod ocr;

/// Initialize the Rust library
#[pymodule]
fn orbit_bot_rust(m: &Bound<'_, PyModule>) -> PyResult<()> {
    #[cfg(feature = "ocr")]
    {
        m.add_function(wrap_pyfunction!(ocr::ocr_image, m)?)?;
        m.add_function(wrap_pyfunction!(ocr::ocr_batch, m)?)?;
    }
    #[cfg(feature = "hashing")]
    {
        m.add_function(wrap_pyfunction!(hashing::hash_sha256, m)?)?;
        m.add_function(wrap_pyfunction!(hashing::hash_blake3, m)?)?;
    }
    #[cfg(feature = "text")]
    {
        m.add_function(wrap_pyfunction!(text::text_similarity, m)?)?;
        m.add_function(wrap_pyfunction!(text::extract_keywords, m)?)?;
    }
    #[cfg(feature = "crypto")]
    {
        m.add_function(wrap_pyfunction!(crypto::encrypt_aes256gcm, m)?)?;
        m.add_function(wrap_pyfunction!(crypto::decrypt_aes256gcm, m)?)?;
    }
    Ok(())
}

#[cfg(feature = "ocr")]
mod ocr {
    use super::*;
    use image::{DynamicImage, GenericImageView, ImageFormat, Luma};
    use imageproc::contrast::adaptive_threshold;
    use imageproc::filter::{gaussian_blur_f32, sharpen};
    use rayon::prelude::*;
    use std::time::Instant;
    use tesseract::Tesseract;

    #[derive(serde::Serialize, serde::Deserialize)]
    pub struct OcrConfig {
        pub upscale_factor: f32,
        pub contrast_boost: f32,
        pub denoise_sigma: f32,
        pub sharpen_amount: f32,
        pub languages: String,
    }

    impl Default for OcrConfig {
        fn default() -> Self {
            Self {
                upscale_factor: 2.0,
                contrast_boost: 2.0,
                denoise_sigma: 1.0,
                sharpen_amount: 1.5,
                languages: "vie+eng".to_string(),
            }
        }
    }

    #[derive(serde::Serialize, serde::Deserialize)]
    pub struct OcrResult {
        pub text: String,
        pub confidence: f32,
        pub language: String,
        pub processing_time_ms: u64,
        pub width: u32,
        pub height: u32,
    }

    fn preprocess_image(img: image::DynamicImage, config: &OcrConfig) -> anyhow::Result<image::DynamicImage> {
        let mut img = img.grayscale();

        // Upscale
        if config.upscale_factor > 1.0 {
            let (w, h) = img.dimensions();
            let new_w = (w as f32 * config.upscale_factor) as u32;
            let new_h = (h as f32 * config.upscale_factor) as u32;
            img = img.resize(new_w, new_h, image::imageops::FilterType::Lanczos3);
        }

        // Denoise
        if config.denoise_sigma > 0.0 {
            img = imageproc::filter::gaussian_blur_f32(&img, config.denoise_sigma);
        }

        // Contrast boost
        if config.contrast_boost != 1.0 {
            let luma = img.to_luma8();
            let (w, h) = luma.dimensions();
            let mut out = image::GrayImage::new(w, h);
            let pixels: Vec<u8> = luma.pixels().map(|p| p.0[0]).collect();
            let min_val = *pixels.iter().min().unwrap_or(&0) as f32;
            let max_val = *pixels.iter().max().unwrap_or(&255) as f32;

            if max_val - min_val >= 1.0 {
                let scale = config.contrast_boost * 255.0 / (max_val - min_val);
                let mut out = image::GrayImage::new(w, h);
                out.par_enumerate_pixels_mut().for_each(|(x, y, pixel)| {
                    let val = luma.get_pixel(x, y).0[0] as f32;
                    let new_val = ((val - min_val) * 255.0 / (max_val - min_val) * config.contrast_boost).clamp(0.0, 255.0) as u8;
                    *pixel = image::Luma([new_val]);
                });
                return Ok(image::DynamicImage::ImageLuma8(out));
            }
        }

        // Sharpen
        if config.sharpen_amount > 0.0 {
            img = imageproc::filter::sharpen(&img);
        }

        // Adaptive threshold
        let thresholded = imageproc::contrast::adaptive_threshold(
            &img.to_luma8(),
            15,
            5,
        );
        Ok(image::DynamicImage::ImageLuma8(thresholded))
    }

    #[pyfunction]
    #[pyo3(signature = (image_path, config = None))]
    pub fn ocr_image(image_path: String, config: Option<OcrConfig>) -> PyResult<OcrResult> {
        let config = config.unwrap_or_default();
        let result = ocr_image_impl(&image_path, config)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))?;
        Ok(result)
    }

    #[pyfunction]
    #[pyo3(signature = (image_paths, config = None))]
    pub fn ocr_batch(image_paths: Vec<String>, config: Option<OcrConfig>) -> PyResult<Vec<OcrResult>> {
        let config = config.unwrap_or_default();
        let results: Vec<OcrResult> = image_paths
            .par_iter()
            .map(|path| ocr_image_impl(path, config.clone()))
            .filter_map(Result::ok)
            .collect();
        Ok(results)
    }

    fn ocr_image_impl(image_path: &str, config: OcrConfig) -> anyhow::Result<OcrResult> {
        let start = std::time::Instant::now();
        let img = image::open(image_path)?;
        let processed = preprocess_image(img, &config)?;

        let temp_path = format!("{}.preprocessed.png", image_path);
        processed.save_with_format(&temp_path, image::ImageFormat::Png)?;

        let mut tess = tesseract::Tesseract::new(None, &config.languages)?;
        tess.set_image(&temp_path)?;
        let text = tess.get_text()?;
        let confidence = tess.get_mean_confidence() as f32;

        let _ = std::fs::remove_file(&temp_path);

        let processing_time = std::time::Instant::now().elapsed().as_millis() as u64;

        Ok(OcrResult {
            text: tess.get_text()?,
            confidence: tess.get_mean_confidence() as f32,
            language: config.languages.clone(),
            processing_time_ms: std::time::Instant::now().elapsed().as_millis() as u64,
            width: 0,
            height: 0,
        })
    }
}

#[cfg(feature = "hashing")]
mod hashing {
    use super::*;
    use sha2::{Sha256, Digest};
    use blake3;

    #[pyfunction]
    #[pyo3(signature = (data, hex = true))]
    pub fn hash_sha256(data: String, hex: bool) -> PyResult<String> {
        let mut hasher = Sha256::new();
        hasher.update(data.as_bytes());
        let result = hasher.finalize();
        if hex {
            Ok(format!("{:x}", result))
        } else {
            Ok(String::from_utf8_lossy(&result).to_string())
        }
    }

    #[pyfunction]
    #[pyo3(signature = (data, hex = true))]
    pub fn hash_blake3(data: String, hex: bool) -> PyResult<String> {
        let hash = blake3::hash(data.as_bytes());
        if hex {
            Ok(hash.to_hex().to_string())
        } else {
            Ok(String::from_utf8_lossy(hash.as_bytes()).to_string())
        }
    }
}

#[cfg(feature = "text")]
mod text {
    use super::*;
    use rayon::prelude::*;

    #[pyfunction]
    #[pyo3(signature = (text1, text2))]
    pub fn text_similarity(text1: String, text2: String) -> PyResult<f32> {
        // Jaccard similarity on word n-grams
        let words1: std::collections::HashSet<_> = text1.split_whitespace().collect();
        let words2: std::collections::HashSet<_> = text2.split_whitespace().collect();

        let intersection = words1.intersection(&words2).count() as f32;
        let union = words1.union(&words2).count() as f32;

        if union == 0.0 {
            Ok(1.0)
        } else {
            Ok(intersection / union)
        }
    }

    #[pyfunction]
    #[pyo3(signature = (text, max_keywords = 10))]
    pub fn extract_keywords(text: String, max_keywords: usize) -> PyResult<Vec<String>> {
        // Simple TF-IDF style keyword extraction
        let words: Vec<String> = text
            .split_whitespace()
            .map(|w| w.to_lowercase())
            .filter(|w| w.len() > 3)
            .collect();

        let mut freq = std::collections::HashMap::new();
        for word in words {
            *freq.entry(word).or_insert(0) += 1;
        }

        let mut sorted: Vec<_> = freq.into_iter().collect();
        sorted.sort_by(|a, b| b.1.cmp(&a.1));

        Ok(sorted.into_iter().take(max_keywords).map(|(w, _)| w).collect())
    }
}

#[cfg(feature = "crypto")]
mod crypto {
    use super::*;
    use ring::aead::{Aad, LessSafeKey, Nonce, UnboundKey, AES_256_GCM};
    use ring::rand::{SecureRandom, SystemRandom};
    use hex;
    use arrayref::array_ref;

    #[pyfunction]
    #[pyo3(signature = (data, key))]
    pub fn encrypt_aes256gcm(data: String, key: String) -> PyResult<String> {
        let key_bytes = hex::decode(&key).map_err(|e| PyErr::new::<pyo3::exceptions::PyValueError, _>(e.to_string()))?;
        if key_bytes.len() != 32 {
            return Err(PyErr::new::<pyo3::exceptions::PyValueError, _>("Key must be 32 bytes (64 hex chars)"));
        }

        let unbound_key = UnboundKey::new(&AES_256_GCM, &key_bytes).map_err(|e| PyErr::new::<pyo3::exceptions::PyValueError, _>(e.to_string()))?;
        let key = LessSafeKey::new(unbound_key);
        let rng = SystemRandom::new();
        let mut nonce_bytes = [0u8; 12];
        rng.fill(&mut nonce_bytes).map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))?;
        let nonce = Nonce::assume_unique_for_key(nonce_bytes);

        let mut data_bytes = data.as_bytes().to_vec();
        key.seal_in_place_append_tag(nonce, Aad::empty(), &mut data_bytes)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))?;

        let mut result = nonce_bytes.to_vec();
        result.append(&mut data_bytes);
        Ok(hex::encode(result))
    }

    #[pyfunction]
    #[pyo3(signature = (data, key))]
    pub fn decrypt_aes256gcm(data: String, key: String) -> PyResult<String> {
        let key_bytes = hex::decode(&key).map_err(|e| PyErr::new::<pyo3::exceptions::PyValueError, _>(e.to_string()))?;
        if key_bytes.len() != 32 {
            return Err(PyErr::new::<pyo3::exceptions::PyValueError, _>("Key must be 32 bytes (64 hex chars)"));
        }

        let data_bytes = hex::decode(&data).map_err(|e| PyErr::new::<pyo3::exceptions::PyValueError, _>(e.to_string()))?;
        if data_bytes.len() < 12 {
            return Err(PyErr::new::<pyo3::exceptions::PyValueError, _>("Invalid ciphertext"));
        }

        let (nonce_bytes, ciphertext) = data_bytes.split_at(12);
        let unbound_key = UnboundKey::new(&AES_256_GCM, &key_bytes).map_err(|e| PyErr::new::<pyo3::exceptions::PyValueError, _>(e.to_string()))?;
        let key = LessSafeKey::new(unbound_key);
        let nonce = Nonce::assume_unique_for_key(*array_ref!(nonce_bytes, 0, 12));

        let mut plaintext = ciphertext.to_vec();
        key.open_in_place(nonce, Aad::empty(), &mut plaintext)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))?;

        Ok(String::from_utf8_lossy(&plaintext).to_string())
    }
}