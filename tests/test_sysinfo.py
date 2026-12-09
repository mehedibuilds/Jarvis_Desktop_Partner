from brain import sysinfo


def test_gpu_line_is_parsed():
    g = sysinfo.parse_gpu("37, 2048, 8192, NVIDIA GeForce RTX 4060 Laptop GPU\n")
    assert g == {"gpu": 37.0, "gpu_mem_used_gb": 2.0, "gpu_mem_total_gb": 8.0, "gpu_name": "NVIDIA GeForce RTX 4060 Laptop GPU"}


def test_bad_gpu_output_means_no_data_not_a_made_up_number():
    for bad in ("", "N/A, N/A, N/A, x", "1,2", "Failed to initialize NVML"):
        assert sysinfo.parse_gpu(bad) is None


def test_vitals_have_disk_and_a_gpu_key():
    v = sysinfo.vitals()
    assert 0 <= v["disk"] <= 100 and v["disk_total_gb"] > 0 and "gpu" in v and "cpu" in v and "ram" in v
