from deploy.config import DeployConfig, ExecutionError
from deploy.git_over_cdn.client import GitOverCdnClient
from deploy.logger import logger
from deploy.utils import *
import glob
import shutil
import subprocess
import tempfile


class GitManager(DeployConfig):
    @cached_property
    def git(self):
        exe = self.filepath('GitExecutable')
        if os.path.exists(exe):
            return exe

        logger.warning(f'GitExecutable: {exe} does not exist, use `git` instead')
        return 'git'

    @staticmethod
    def remove(file):
        try:
            os.remove(file)
            logger.info(f'Removed file: {file}')
        except FileNotFoundError:
            logger.info(f'File not found: {file}')

    def git_repository_init(
            self, repo, source='origin', branch='master', proxy='', ssl_verify=True
    ):
        logger.hr('Git Init', 1)
        if not self.execute(f'"{self.git}" init', allow_failure=True):
            self.remove('./.git/config')
            self.remove('./.git/index')
            self.remove('./.git/HEAD')
            self.execute(f'"{self.git}" init')

        logger.hr('Set Git Proxy', 1)
        if proxy:
            self.execute(f'"{self.git}" config --local http.proxy {proxy}')
            self.execute(f'"{self.git}" config --local https.proxy {proxy}')
        else:
            self.execute(f'"{self.git}" config --local --unset http.proxy', allow_failure=True)
            self.execute(f'"{self.git}" config --local --unset https.proxy', allow_failure=True)

        if ssl_verify:
            self.execute(f'"{self.git}" config --local http.sslVerify true', allow_failure=True)
        else:
            self.execute(f'"{self.git}" config --local http.sslVerify false', allow_failure=True)

        logger.hr('Set Git Repository', 1)
        if not self.execute(f'"{self.git}" remote set-url {source} {repo}', allow_failure=True):
            self.execute(f'"{self.git}" remote add {source} {repo}')

        logger.hr('Fetch Repository Branch', 1)
        self.execute(f'"{self.git}" fetch {source} {branch}')

        logger.hr('Pull Repository Branch', 1)
        # Remove git lock
        for lock_file in [
            './.git/index.lock',
            './.git/HEAD.lock',
        ] + glob.glob('./.git/refs/heads/*.lock'):
            if os.path.exists(lock_file):
                logger.info(f'Lock file {lock_file} exists, removing')
                os.remove(lock_file)
        # Detect current branch
        result = subprocess.run(
            [self.git, '-C', self.root_filepath, 'rev-parse', '--abbrev-ref', 'HEAD'],
            capture_output=True, text=True, timeout=10
        )
        current = result.stdout.strip()
        if current == 'master':
            # One-time migration from master to a development branch
            result = subprocess.run(
                [self.git, '-C', self.root_filepath, 'rev-parse', '--verify', 'refs/heads/custom'],
                capture_output=True, text=True, timeout=10
            )
            if result.returncode == 0:
                self.execute(f'"{self.git}" checkout custom')
            else:
                self.execute(f'"{self.git}" checkout -b custom')
        # Reset master to upstream
        self.execute(f'"{self.git}" branch -f master {source}/master')
        # Check if there are local commits to preserve
        result = subprocess.run(
            [self.git, '-C', self.root_filepath, 'rev-list', '--count', f'{source}/master..HEAD'],
            capture_output=True, text=True, timeout=10
        )
        local_commits = int(result.stdout.strip())
        if local_commits == 0:
            # No local commits — fast-forward is safe
            self.execute(f'"{self.git}" merge --ff-only {source}/master')
        else:
            # Dry-run rebase in a temporary worktree
            temp_dir = tempfile.mkdtemp(prefix='alas_rebase_check_')
            try:
                self.execute(f'"{self.git}" worktree add --detach "{temp_dir}" HEAD')
                result = subprocess.run(
                    [self.git, 'rebase', f'{source}/master'],
                    cwd=temp_dir, capture_output=True, text=True, timeout=300
                )
                if result.returncode != 0:
                    # Abort the temp worktree rebase
                    subprocess.run(
                        [self.git, 'rebase', '--abort'],
                        cwd=temp_dir, capture_output=True, timeout=60
                    )
                    logger.error('Rebase conflict detected in dry-run — manual resolution required')
                    raise subprocess.CalledProcessError(
                        result.returncode,
                        [self.git, 'rebase', f'{source}/master']
                    )
            finally:
                self.execute(f'"{self.git}" worktree remove "{temp_dir}" --force')
                if os.path.exists(temp_dir):
                    shutil.rmtree(temp_dir, ignore_errors=True)
            # Apply the verified rebase to the actual working tree
            self.execute(f'"{self.git}" rebase {source}/master')

        logger.hr('Show Version', 1)
        self.execute(f'"{self.git}" --no-pager log --no-merges -1')

    @property
    def goc_client(self):
        client = GitOverCdnClient(
            url=[
                'https://1818706573.cdn.123clouddisk.com/1818706573/pack/LmeSzinc_AzurLaneAutoScript_master',
                'https://vip.123pan.cn/1818706573/pack/LmeSzinc_AzurLaneAutoScript_master',
            ],
            folder=self.root_filepath,
            source='origin',
            branch='master',
            git=self.git,
        )
        client.logger = logger
        return client

    def git_install(self):
        logger.hr('Update Alas', 0)

        if not self.AutoUpdate:
            logger.info('AutoUpdate is disabled, skip')
            return

        if self.GitOverCdn:
            if self.goc_client.update():
                return

        self.git_repository_init(
            repo=self.Repository,
            source='origin',
            branch=self.Branch,
            proxy=self.GitProxy,
            ssl_verify=self.SSLVerify,
        )


if __name__ == '__main__':
    self = GitManager()
    self.goc_client.get_status()
