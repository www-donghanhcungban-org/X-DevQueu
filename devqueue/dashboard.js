const $=id=>document.getElementById(id);
const labels={queued:"Đang chờ",running:"Đang chạy",succeeded:"Hoàn tất",failed:"Lỗi",cancelled:"Đã hủy",interrupted:"Gián đoạn",blocked:"Cần xử lý"};
function bytes(value){return value==null?"—":(value/1073741824).toFixed(2)+" GiB"}
function cell(row,value,className){const td=document.createElement("td");td.textContent=value;if(className)td.className=className;row.append(td);return td}
async function refresh(){try{
 const response=await fetch("/api/status",{cache:"no-store",headers:{"X-DevQueue-Token":location.hash.slice(1)}});const data=await response.json();if(!response.ok)throw new Error(data.error||"Không đọc được trạng thái");
 const p=data.policy,m=data.memory,active=p.active||data.jobs.some(j=>j.state==="running"||j.state==="blocked"),test=!p.enforcement;
 const actual=p.actual_cpu_percent||{},heavy=active?(test?p.heavy_cpu_percent:actual.heavy):0,common=test?p.common_cpu_percent:actual.common;
 const percent=value=>typeof value==="number"?Number(value.toFixed(2))+"%":"—";
 const width=value=>typeof value==="number"?Math.min(100,Math.max(0,value))+"%":"0%";
 $("connection").textContent=test?"CHẾ ĐỘ KIỂM THỬ":(p.quota_verified?"Đã kết nối":"Cần kiểm tra hạn mức");
 $("heavy-percent").textContent=percent(heavy);$("common-percent").textContent=percent(common);$("heavy-bar").style.width=width(heavy);$("common-bar").style.width=width(common);
 $("cpu-note").textContent=test?"Kiểm thử logic: không áp hạn mức CPU/RAM thực tế.":(!p.quota_verified?"Hạn mức đọc từ kernel chưa khớp chính sách hoặc chưa xác nhận được; xem trạng thái bên dưới.":(active?"Trần CPU đọc từ kernel cho các nhóm được quản lý; đây không phải số CPU đang sử dụng.":"Chưa có tác vụ nặng chạy. Trần CPU nhóm chung đã được xác nhận từ kernel."));
 $("heavy-ram").textContent=bytes(m.heavy_cap);$("common-ram").textContent=bytes(m.common_cap);$("grant-ram").textContent=bytes(m.allocatable);$("reserve-ram").textContent=bytes(m.reserve);
 const notice=data.error||data.waiting_reason||m.error||"";$("notice").textContent=notice;$("notice").style.display=notice?"block":"none";
 $("jobs").replaceChildren();for(const j of data.jobs.slice(0,60)){const row=document.createElement("tr");cell(row,j.session);const state=cell(row,"");const badge=document.createElement("span");badge.className="state "+j.state;badge.textContent=labels[j.state]||j.state;state.append(badge);const cmd=cell(row,j.command.join(" "),"command");cmd.title=j.id;cell(row,bytes(j.allocated_memory_bytes));cell(row,j.exit_code==null?"—":String(j.exit_code));$("jobs").append(row)}$("empty").style.display=data.jobs.length?"none":"block";$("updated").textContent="Cập nhật "+new Date().toLocaleTimeString("vi-VN")+".";
 }catch(error){$("connection").textContent="Mất kết nối";$("notice").textContent=error.message;$("notice").style.display="block";$("heavy-percent").textContent="—";$("common-percent").textContent="—";$("heavy-bar").style.width="0%";$("common-bar").style.width="0%";$("cpu-note").textContent="Chưa có số đo mới. Không thể xác nhận hạn mức khi mất kết nối."}}
refresh();setInterval(refresh,1500);
