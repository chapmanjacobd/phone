# Defined interactively
function git.remote.pakon
    git remote remove origin
    set user xk
    git remote add server ssh://$user@pakon/home/$user/github/xk/(path basename (pwd))/
    git branch --set-upstream-to=server/main main
    git fetch
end
