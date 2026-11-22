@echo off
echo =======================================================
echo     AI Auto Editor Git Sync Tool (Async & CF Workers)
echo =======================================================
echo.

echo [1/3] Switching to branch 1.0.1.06...
git checkout 1.0.1.06 2>nul || git checkout -b 1.0.1.06

echo.
echo [2/3] Adding files and committing locally...
git add .
git commit -m "feat: add AI video editor project to resume, add CF workers async polling module and docs"

echo.
echo [3/3] Pushing to GitHub remote branch 1.0.1.06...
git push -u origin 1.0.1.06

echo.
echo =======================================================
echo                 Git Sync Finished!
echo =======================================================
pause
