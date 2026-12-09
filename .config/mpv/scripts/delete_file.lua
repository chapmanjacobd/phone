local utils = require "mp.utils"

local del_list = {}

local function contain_index(list, item)
    for i, v in ipairs(list) do
        if v == item then
            return i
        end
    end
end

local function mark_delete()
    local file_path = mp.get_property_native("path")
    local work_dir = mp.get_property_native("working-directory")
    if not file_path then
        return
    end

    -- join_path returns an absolute path unchanged
    local final_path = utils.join_path(work_dir, file_path)

    local i = contain_index(del_list, final_path)
    if i then
        table.remove(del_list, i)
        mp.osd_message("undeleting current file")
    else
        del_list[#del_list + 1] = final_path
        mp.osd_message("deleting current file")
    end
end

local function delete()
    for _, path in ipairs(del_list) do
        mp.msg.info("deleting: " .. path)
        local ok, err = os.remove(path)
        if not ok then
            mp.msg.error(("failed to delete %s: %s"):format(path, err or "unknown error"))
        end
    end
end

mp.add_key_binding("ctrl+DEL", "delete_file", mark_delete)
mp.register_event("shutdown", delete)
