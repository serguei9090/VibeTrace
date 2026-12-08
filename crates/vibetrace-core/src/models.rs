//! Data structures shared across the Rust native workspace scanner and PyO3 bridge.

use pyo3::prelude::*;
use pyo3::types::PyBytes;

#[pyclass]
#[derive(Debug, Clone)]
pub struct RustFileDelta {
    #[pyo3(get)]
    pub rel_path: String,
    #[pyo3(get)]
    pub content_hash: String,
    pub source_bytes: Vec<u8>,
}

#[pymethods]
impl RustFileDelta {
    #[getter]
    fn source_bytes<'py>(&self, py: Python<'py>) -> Bound<'py, PyBytes> {
        PyBytes::new(py, &self.source_bytes)
    }
}

#[pyclass(get_all)]
#[derive(Debug, Clone)]
pub struct RustWorkspaceScanResult {
    pub dirty_files: Vec<RustFileDelta>,
    pub unchanged_files: Vec<String>,
    pub deleted_files: Vec<String>,
    pub total_seen: usize,
}
