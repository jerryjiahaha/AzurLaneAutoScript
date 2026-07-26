import configparser
import os
import glob
import shutil
import subprocess
import tempfile

from deploy.Windows.config import DeployConfig, ExecutionError
from deploy.Windows.logger import Progress, logger
from deploy.Windows.utils import cached_property
from deploy.git_over_cdn.client import GitOverCdnClient


class GitConfigParser(configparser.ConfigParser):
    def check(self, section, option, value):
        result = self.get(section, option, fallback=None)
        if result == value:
            logger.info(f'Git config {section}.{option} = {value}')
            return True
        else:
            return False


class GitOverCdnClientWindows(GitOverCdnClient):
    def update(self, *args, **kwargs):
        Progress.GitInit()
        _ = super().update(*args, **kwargs)
        Progress.GitShowVersion()
        return _

    @cached_property
    def latest_commit(self) -> str:
        _ = super().latest_commit
        Progress.GitLatestCommit()
        return _

    def download_pack(self):
        _ = super().download_pack()
        Progress.GitDownloadPack()
        return _


class GitManager(DeployConfig):
    @staticmethod
    def remove(file):
        try:
            os.remove(file)
            logger.info(f'Removed file: {file}')
        except FileNotFoundError:
            logger.info(f'File not found: {file}')

    @cached_property
    def git_config(self):
        conf = GitConfigParser()
        conf.read('./.git/config')
        return conf

    def git_repository_init(
            self, repo, source='origin', branch='master', proxy='', ssl_verify=True
    ):
        logger.hr('Git Init', 1)
        if not self.execute(f'"{self.git}" init', allow_failure=True):
            self.remove('./.git/config')
            self.remove('./.git/index')
            self.remove('./.git/HEAD')
            self.remove('./.git/ORIG_HEAD')
            self.execute(f'"{self.git}" init')
        Progress.GitInit()

        logger.hr('Set Git Proxy', 1)
        if proxy:
            if not self.git_config.check('http', 'proxy', value=proxy):
                self.execute(f'"{self.git}" config --local http.proxy {proxy}')
            if not self.git_config.check('https', 'proxy', value=proxy):
                self.execute(f'"{self.git}" config --local https.proxy {proxy}')
        else:
            if not self.git_config.check('http', 'proxy', value=None):
                self.execute(f'"{self.git}" config --local --unset http.proxy', allow_failure=True)
            if not self.git_config.check('https', 'proxy', value=None):
                self.execute(f'"{self.git}" config --local --unset https.proxy', allow_failure=True)

        if ssl_verify:
            if not self.git_config.check('http', 'sslVerify', value='true'):
                self.execute(f'"{self.git}" config --local http.sslVerify true', allow_failure=True)
        else:
            if not self.git_config.check('http', 'sslVerify', value='false'):
                self.execute(f'"{self.git}" config --local http.sslVerify false', allow_failure=True)
        Progress.GitSetConfig()

        logger.hr('Set Git Repository', 1)
        if not self.git_config.check(f'remote "{source}"', 'url', value=repo):
            if not self.execute(f'"{self.git}" remote set-url {source} {repo}', allow_failure=True):
                self.execute(f'"{self.git}" remote add {source} {repo}')
        Progress.GitSetRepo()

        logger.hr('Fetch Repository Branch', 1)
        self.execute(f'"{self.git}" fetch {source} {branch}')
        Progress.GitFetch()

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
        current = self.subprocess_execute([
            self.git, 'rev-parse', '--abbrev-ref', 'HEAD'
        ]).strip()
        if current == 'master':
            result = self.subprocess_execute([
                self.git, 'rev-parse', '--verify', 'refs/heads/custom'
            ]).strip()
            if result:
                self.execute(f'"{self.git}" checkout custom')
            else:
                self.execute(f'"{self.git}" checkout -b custom')
        # Reset master to upstream
        self.execute(f'"{self.git}" branch -f master {source}/master')
        # Check if there are local commits to preserve
        result = self.subprocess_execute([self.git, 'rev-list', '--count', f'{source}/master..HEAD']).strip()
        local_commits = int(result) if result else 0
        if local_commits == 0:
            # No local commits — fast-forward is safe
            self.execute(f'"{self.git}" merge --ff-only {source}/master')
        else:
            # Dry-run rebase in a temporary worktree
            temp_dir = tempfile.mkdtemp(prefix='alas_rebase_check_')
            try:
                self.subprocess_execute([self.git, 'worktree', 'add', '--detach', temp_dir, 'HEAD'])
                process = subprocess.run(
                    [self.git, 'rebase', f'{source}/master'],
                    cwd=temp_dir, capture_output=True, text=True, timeout=300
                )
                if process.returncode != 0:
                    # Abort the temp worktree rebase
                    subprocess.run(
                        [self.git, 'rebase', '--abort'],
                        cwd=temp_dir, capture_output=True, timeout=60
                    )
                    logger.error('Rebase conflict detected in dry-run — manual resolution required')
                    raise RuntimeError(
                        f'Rebase conflict when rebasing onto {source}/master — manual resolution required'
                    )
            finally:
                self.subprocess_execute([self.git, 'worktree', 'remove', temp_dir, '--force'])
                if os.path.exists(temp_dir):
                    shutil.rmtree(temp_dir, ignore_errors=True)
            # Apply the verified rebase to the actual working tree
            self.execute(f'"{self.git}" rebase {source}/master')
        Progress.GitReset()
        Progress.GitCheckout()

        logger.hr('Show Version', 1)
        self.execute(f'"{self.git}" --no-pager log --no-merges -1')
        Progress.GitShowVersion()

    @property
    def goc_client(self):
        client = GitOverCdnClient(
            url='https://vip.123pan.cn/1815343254/pack/LmeSzinc_StarRailCopilot_master',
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
            Progress.GitShowVersion()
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
