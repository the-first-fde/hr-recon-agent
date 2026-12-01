import pytest


@pytest.fixture
def symlink_or_skip():
    def create(link, target, *, target_is_directory=False):
        try:
            link.symlink_to(target, target_is_directory=target_is_directory)
        except OSError:
            pytest.skip("symlink 를 만들 권한이 없음")

    return create
