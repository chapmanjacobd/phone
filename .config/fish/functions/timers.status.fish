# Defined interactively
function timers.status
    for service in (systemctl --user list-timers --all --no-pager --no-legend --state=running | awk '{print $NF}')
        if not contains $service -- firefox.service
            begin
                pstree -a -p (service.pid $service)
                timers.log $service
            end | less -FSRXc
        end
    end
end
