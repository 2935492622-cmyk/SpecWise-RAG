if __package__:
    from .download_reranker import download
else:
    from download_reranker import download


if __name__ == "__main__":
    download("BAAI/bge-m3", "BGE_M3_PATH")
