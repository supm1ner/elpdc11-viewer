fn main() {
    println!("cargo:rerun-if-changed=native/dshow.cpp");
    if std::env::var("CARGO_CFG_TARGET_OS").as_deref() == Ok("windows") {
        let mut b=cc::Build::new();
        b.cpp(true).file("native/dshow.cpp")
            .flag_if_supported("/std:c++17").flag_if_supported("/EHsc").flag_if_supported("/utf-8")
            .flag_if_supported("-std=c++17")
            .define("NOMINMAX",None).define("UNICODE",None).define("_UNICODE",None)
            .compile("fizik_directshow");
        for lib in ["strmiids","ole32","oleaut32","uuid"] {println!("cargo:rustc-link-lib={lib}");}
    }
    tauri_build::build()
}
